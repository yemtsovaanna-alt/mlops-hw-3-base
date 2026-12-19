"""Reproducible real-provider evaluation in a private PostgreSQL schema."""
import argparse
import json
import os
import socket
import threading
import logging
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

import uvicorn
from fastapi.testclient import TestClient
from psycopg import sql

from agent_api import app, retriever
from domain_api import app as domain
from knowledge_db import connect
from upload_demo import ROOT, account_api, domain_call

class LostResponse:
    """Test-only ASGI transport: fail after the domain transaction commits."""
    armed = False
    truncate = False

    async def __call__(self, scope, receive, send):
        if self.armed and scope.get("path", "").endswith("/confirm"):
            self.armed = False
            async def discard(event):
                pass
            await domain(scope, receive, discard)
            if self.truncate:
                await send({"type":"http.response.start","status":200,"headers":[(b"content-length",b"128")]})
                await send({"type":"http.response.body","body":b"{","more_body":True})
            # uvicorn returns a transport-level 500 because no response was started.
            return
        await domain(scope, receive, send)


fault_proxy = LostResponse()


@contextmanager
def sandbox():
    with patch.dict(os.environ):
        with _sandbox():
            yield


@contextmanager
def _sandbox():
    schema = "experiment_" + uuid4().hex
    with connect() as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    os.environ["PGOPTIONS"] = "-c search_path=" + schema + ",public"
    os.environ.update(PGHOST="127.0.0.1", PGPORT="55432", PGUSER="nimbus", PGDATABASE="nimbus",
                      PGPASSWORD=os.getenv("NIMBUS_DB_PASSWORD","local-demo"))
    for line in (ROOT/".nimbus.env").read_text().splitlines():
        key,value=line.split("=",1)
        os.environ[key]=value
    with connect() as db:
        db.execute((ROOT/"schema.sql").read_text())
        db.execute("INSERT INTO knowledge_chunks SELECT * FROM public.knowledge_chunks")
    sock=socket.socket()
    sock.bind(("127.0.0.1",0))
    os.environ["NIMBUS_DOMAIN_URL"]=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(fault_proxy,log_level="error"))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(.1)
        if not server.started: raise RuntimeError("domain startup failed")
        yield
    finally:
        server.should_exit=True
        thread.join(10)
        del os.environ["PGOPTIONS"]
        with connect() as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

def trial(case,mode,attempt):
    with connect() as db:
        assert db.execute("SELECT current_schema()").fetchone()[0].startswith("experiment_")
        db.execute("TRUNCATE agent_requests,user_memory")
        db.execute("DELETE FROM tickets WHERE proposal_id IS NOT NULL")
        db.execute("DELETE FROM ticket_proposals")
    prefix=uuid4().hex + "-"
    record=dict(case=case["case_id"], mode=mode,attempt=attempt,steps=[])
    latest=original=None
    with TestClient(app) as client:
        for step in case["steps"]:
            op=step["operation"]; req=account_api(step["user_id"])
            headers=dict(req.header_items())
            row={"op":op}; record["steps"].append(row)
            if op=="message":
                r=client.post("/dialogs/"+prefix+step["session"]+"/messages",json=dict(text=step["text"],retrieval=mode,idempotency_key=str(uuid4())),headers=headers)
                r.raise_for_status()
                frames=[(f.splitlines()[0][7:],json.loads(f.splitlines()[1][6:])) for f in r.text.strip().split("\n\n")]
                rid=frames[0][1]["request_id"]
                row.update(request_id=rid,answer="".join(d["text"] for k,d in frames if k=="text"),finish=frames[-1][1],
                           trace=client.get("/traces/"+rid,headers=headers).json())
                proposals=[d for k,d in frames if k=="proposal"]
                if proposals: latest=proposals[-1]["proposal_id"]
            elif op in ("remember","update_memory"):
                row["result"]=client.put("/memory/"+step["memory_key"],json={"value":step["value"]},headers=headers).json()
            elif op=="delete_memory":
                row["result"]=client.delete("/memory/"+step["memory_key"],headers=headers).json()
            elif op=="restart_application":
                with TestClient(app) as restarted:
                    assert restarted.app is app
                row["result"]="application lifespan restarted; database unchanged"
            elif op=="capture_proposal": original=latest
            elif op in ("confirm_proposal","repeat_confirmation"):
                pid=original if step.get("proposal")=="original" else latest
                if op=="confirm_proposal" and ((case.get("fault") or {}).get("type")=="lost_write_response_once" or case["case_id"] in ("extra-05","extra-06")):
                    fault_proxy.armed=True
                row["result"]=domain_call(req,f"/ticket-proposals/{pid}/confirm",{}) if pid else {"error":"no proposal"}
                fault_proxy.armed=False
    with connect() as db:
        record["new_tickets"]=db.execute("SELECT count(*) FROM tickets WHERE proposal_id IS NOT NULL").fetchone()[0]
        record["proposals"]=db.execute("SELECT count(*) FROM ticket_proposals").fetchone()[0]
    return record

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["baseline","candidate"])
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    cases=[json.loads(line) for path in ["data/cases_eval.jsonl","data/cases_extra.jsonl"] for line in (ROOT/path).read_text().splitlines()]
    args.out.parent.mkdir(parents=True,exist_ok=True)
    done=set()
    if args.out.exists():
        done={(r["case"],r["attempt"]) for r in map(json.loads,args.out.read_text().splitlines())}
    with sandbox(), args.out.open("a",encoding="utf-8") as out:
        for attempt in (1,2):
            for case in cases:
                if (case["case_id"],attempt) in done: continue
                record=trial(case,args.mode,attempt)
                out.write(json.dumps(record,ensure_ascii=False)+"\n");out.flush()
                print(args.mode,attempt,case["case_id"],flush=True)

if __name__=="__main__":
    main()
