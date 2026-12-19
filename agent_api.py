"""HTTP entry point for the streaming NimbusDesk agent."""
import asyncio
import json
import os
from contextlib import asynccontextmanager
from functools import lru_cache
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4
from hashlib import sha256

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import HTMLResponse, StreamingResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

import memory_store
from provider_stream import lines
from knowledge_db import connect
from settings import settings
from upload_demo import DATA, ROOT, TOOLS, account_api, execute_tool, search, domain_call
from urllib.parse import quote


@asynccontextmanager
async def lifespan(app):
    with connect() as db:
        db.execute((ROOT / "schema.sql").read_text())
    yield


capacity = asyncio.Semaphore(settings("agent")["max_parallel_requests"])
app = FastAPI(title="NimbusDesk agent API", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


def identity(auth: HTTPAuthorizationCredentials = Depends(bearer)):
    if auth:
        for actor in json.loads((DATA / "service_state.json").read_text())["identities"]:
            req = account_api(actor["user_id"])
            if req.get_header("Authorization") == "Bearer " + auth.credentials:
                return actor, req
    raise HTTPException(401, "Unknown token")


class Preference(BaseModel):
    value: str = Field(min_length=1, max_length=500, pattern=r"\S")


@app.put("/memory/{memory_key}")
def remember(memory_key: str, preference: Preference, principal=Depends(identity)):
    if not 1 <= len(memory_key) <= 80:
        raise HTTPException(422, "Invalid memory key")
    return memory_store.write(principal[0], memory_key, preference.value.strip())


@app.delete("/memory/{memory_key}")
def forget(memory_key: str, principal=Depends(identity)):
    return memory_store.forget(principal[0], memory_key)


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=16000)
    idempotency_key: str = Field(min_length=1, max_length=200)
    retrieval: Literal["lexical", "baseline", "candidate"] = os.getenv("NIMBUS_CONFIG", "baseline")


def event(kind, **fields):
    return f"event: {kind}\ndata: {json.dumps(fields, ensure_ascii=False)}\n\n"


@lru_cache(maxsize=2)
def retriever(mode):
    from retrieval import Retriever
    return Retriever(rerank=mode == "candidate")


async def generate(messages, account, lookup, counts, transport=None):
    budget = settings("agent")
    provider = os.getenv("NIMBUS_LLM", "ollama")
    conf = settings("llm")[provider]
    headers = {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]} if provider == "openai" else {}
    model = os.getenv("OLLAMA_MODEL" if provider == "ollama" else "OPENAI_MODEL", conf["model"])
    remaining = budget["max_tool_calls"]
    sources = dict(counts.get("sources", {}))
    seen_calls = set()
    async with httpx.AsyncClient(timeout=conf["timeout_seconds"], headers=headers, transport=transport) as client:
        for step in range(1, budget["max_steps"] + 1):
            calls = {}
            content = []
            payload = dict(model=model, messages=messages, tools=TOOLS, stream=True, stream_options={"include_usage": True}, temperature=0, max_tokens=conf["max_tokens"])
            finished = False
            async for line in lines(client, conf["endpoint"] + "/v1/chat/completions",
                                    payload, counts, {**budget["provider_retry"], "max_input_bytes": budget["max_input_bytes"]}, step):
                if line == "data: [DONE]":
                    finished = True
                    continue
                if not line.startswith("data: "):
                    continue
                item = json.loads(line[6:])
                if item.get("usage"):
                    counts["attempts"][-1]["usage"] = item["usage"]
                if not item.get("choices"):
                    continue
                choice = item["choices"][0]
                if choice.get("finish_reason") == "length":
                    raise RuntimeError("model_output_limit")
                delta = choice["delta"]
                if fragment := delta.get("content"):
                    content.append(fragment)
                    yield "text", {"text": fragment}
                for part in delta.get("tool_calls", []):
                    call = calls.setdefault(part["index"], {"id": "", "type": "function",
                        "function": {"name": "", "arguments": ""}})
                    call["id"] += part.get("id") or ""
                    for key in ("name", "arguments"):
                        call["function"][key] += part.get("function", {}).get(key) or ""
            if not finished:
                raise RuntimeError("incomplete_model_stream")
            if not calls:
                if not content:
                    raise RuntimeError("empty_model_response")
                if sources:
                    yield "text", {"text": "\n\nДокументы из поиска: " + ", ".join(sources.values())}
                return
            if len(calls) > remaining:
                break
            remaining -= len(calls)
            messages.append({"role": "assistant", "content": "".join(content) or None, "tool_calls": list(calls.values())})
            for call in calls.values():
                fn = call["function"]
                fingerprint = (fn["name"], fn["arguments"])
                if fingerprint in seen_calls:
                    raise RuntimeError("repeated_tool_call")
                seen_calls.add(fingerprint)
                t0 = monotonic()
                result = await asyncio.to_thread(execute_tool, fn["name"], fn["arguments"], account, lookup)
                counts.setdefault("tools", []).append({"name":fn["name"], "arguments":fn["arguments"],
                    "result":result,"duration_ms":round((monotonic()-t0)*1000)})
                if fn["name"] == "prepare_ticket" and "proposal_id" in result:
                    yield "proposal", result
                if fn["name"] == "search_knowledge":
                    for doc in result.get("documents", [result]):
                        if "document_id" in doc:
                            label = f"{doc['document_id']} v{doc['version']}"
                            sources[doc["document_id"]] = f"[{label}]({doc['source']})"
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, ensure_ascii=False)})
    raise RuntimeError("agent_step_limit")


@app.get("/health")
def health():
    with connect() as db:
        db.execute("SELECT 1").fetchone()
    return {"agent": "ok", "postgres": "ok"}


@app.get("/viewer", response_class=HTMLResponse)
def viewer():
    return (ROOT / "trace_view.html").read_text()


@app.get("/trace-list")
def list_traces(principal=Depends(identity)):
    actor = principal[0]
    with connect() as db:
        rows = db.execute("""SELECT id,state,started_at FROM agent_requests
            WHERE tenant_id=%s AND user_id=%s ORDER BY started_at DESC LIMIT 100""",
            (actor["tenant_id"],actor["user_id"])).fetchall()
    return [dict(request_id=i,state=s,started_at=t) for i,s,t in rows]


@app.get("/traces/{request_id}")
def trace(request_id: UUID, principal=Depends(identity)):
    actor = principal[0]
    with connect() as db:
        row = db.execute("""SELECT state,first_text_ms,trace,provider_attempts FROM agent_requests
            WHERE id=%s AND tenant_id=%s AND user_id=%s""", (request_id,actor["tenant_id"],actor["user_id"])).fetchone()
    if not row:
        raise HTTPException(404, "Unknown request")
    return dict(request_id=request_id,state=row[0],first_text_ms=row[1],trace=row[2],attempts=row[3])


@app.post("/dialogs/{session_id}/messages")
async def send(session_id: str, message: Message, principal=Depends(identity)):
    started = monotonic()
    actor, account = principal
    account.add_header("X-Dialog", session_id)
    scope = (actor["tenant_id"], actor["user_id"], session_id)
    db = connect()
    db.autocommit = True
    args = scope + (message.idempotency_key,)
    try:
        locked = db.execute("SELECT pg_try_advisory_lock(hashtextextended(%s,0))",
                            (json.dumps(scope),)).fetchone()[0]
        if not locked:
            raise HTTPException(409, "Dialog busy")
        where = "tenant_id=%s AND user_id=%s AND session_id=%s"
        db.execute("UPDATE agent_requests SET state='error', error='interrupted' WHERE " + where +
                   " AND state='running'", scope)
        previous = db.execute("SELECT id,question,retrieval,state,answer,proposal,error FROM agent_requests WHERE "
                              + where + " AND idem_key=%s", args).fetchone()
        if previous:
            rid, question, mode, state, answer, proposal, error = previous
            if (question, mode) != (message.text, message.retrieval):
                raise HTTPException(409, "Key used with different payload")
            frames = [event("start", request_id=str(rid), replay=True)]
            if answer:
                frames.append(event("text", text=answer))
            if proposal:
                frames.append(event("proposal", **proposal))
            frames.append(event("finish", state=state, error=error))
            db.close()
            return StreamingResponse(iter(frames), media_type="text/event-stream")
        history = db.execute("SELECT question,answer FROM agent_requests WHERE " + where +
                             " AND state='completed' AND started_at >= COALESCE((SELECT max(changed_at) FROM user_memory "
                             "WHERE tenant_id=%s AND user_id=%s),'-infinity'::timestamptz) ORDER BY started_at DESC LIMIT 8",
                             scope + scope[:2]).fetchall()
        rid = uuid4()
        db.execute("""INSERT INTO agent_requests(id,tenant_id,user_id,session_id,idem_key,question,retrieval,state)
                      VALUES(%s,%s,%s,%s,%s,%s,%s,'running')""", (rid,) + args + (message.text, message.retrieval))
    except BaseException:
        db.close()
        raise

    def lookup(query):
        if message.retrieval == "lexical":
            return search(query)
        dense, ranked = retriever(message.retrieval).retrieve(query, actor["user_id"])
        rows = ranked if message.retrieval == "candidate" else dense
        return {"documents": [{**doc, "score": score} for doc, score in rows[:settings("retrieval")["top_k"]]]}

    async def stream():
        state, error = "cancelled", "client_disconnect"
        pieces, counts = [], {"calls": 0, "attempts": [], "tools": []}
        revision = sha256(b"".join(p.read_bytes() for p in sorted((ROOT / "configs").glob("*.yaml"))) + message.retrieval.encode()).hexdigest()[:16]
        audit = {"revision": revision, "retrieval": message.retrieval, "history_pairs": len(history),
                 "tools": counts["tools"], "filters": {"tenant": actor["tenant_id"], "role": actor["role"], "status": "current"}}
        first_ms = proposal = None
        try:
            yield event("start", request_id=str(rid), replay=False)
            messages = [{"role": "system", "content": settings("agent")["system_prompt"]}]
            for question, answer in reversed(history):
                messages.extend([{"role": "user", "content": question}, {"role": "assistant", "content": answer}])
            async with asyncio.timeout(settings("agent")["request_timeout_seconds"]), capacity:
                t0 = monotonic()
                advanced = await asyncio.to_thread(domain_call, account, "/dialogs/" + quote(session_id, safe="") + "/advance", {})
                if "error" in advanced:
                    raise RuntimeError("domain_unavailable")
                facts = await asyncio.to_thread(memory_store.find, actor, message.text)
                audit["memory_ms"] = round((monotonic()-t0)*1000)
                audit["memory_keys"] = [f["key"] for f in facts]
                if facts:
                    messages.append({"role": "user", "name": "user_preferences",
                                     "content": json.dumps(facts, ensure_ascii=False)})
                messages.append({"role": "user", "content": message.text})
                if message.retrieval != "lexical":
                    t0 = monotonic()
                    result = await asyncio.to_thread(lookup, message.text)
                    args_json = json.dumps({"query":message.text}, ensure_ascii=False)
                    counts["tools"].append({"name":"search_knowledge","phase":"prefetch","arguments":args_json,
                                            "result":result,"duration_ms":round((monotonic()-t0)*1000)})
                    call = {"id":"prefetch", "type":"function", "function":{"name":"search_knowledge","arguments":args_json}}
                    messages.extend([{"role":"assistant","content":None,"tool_calls":[call]},
                                     {"role":"tool","tool_call_id":"prefetch","content":json.dumps(result,ensure_ascii=False)}])
                    counts["sources"] = {d["document_id"]:f"[{d['document_id']} v{d['version']}]({d['source']})"
                                         for d in result["documents"]}
                async for kind, data in generate(messages, account, lookup, counts):
                    if kind == "proposal":
                        proposal = data
                        continue
                    pieces.append(data["text"])
                    if first_ms is None and data["text"].strip():
                        first_ms = round((monotonic() - started) * 1000)
                    yield event(kind, **data)
            state, error = "completed", None
        except TimeoutError:
            state, error = "error", "request_deadline"
        except Exception as exc:
            state, error = "error", str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        finally:
            try:
                audit["total_ms"] = round((monotonic()-started)*1000)
                db.execute("""UPDATE agent_requests SET state=%s,error=%s,answer=%s,proposal=%s,
                           model_calls=%s,first_text_ms=%s,provider_attempts=%s,trace=%s WHERE id=%s""",
                           (state, error, "".join(pieces) if state == "completed" else None,
                            Jsonb(proposal) if proposal and state == "completed" else None,
                            counts["calls"], first_ms, Jsonb(counts["attempts"]), Jsonb(audit), rid))
            finally:
                db.close()
        if state == "completed" and proposal:
            yield event("proposal", **proposal)
        yield event("finish", state=state, error=error)

    return StreamingResponse(stream(), media_type="text/event-stream")
