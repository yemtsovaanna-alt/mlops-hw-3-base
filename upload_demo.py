"""First NimbusDesk scenario. Run with Python 3.10+ from a clean clone."""
import argparse
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from settings import settings

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


def account_api(user):
    key = "NIMBUS_TOKEN_" + user.upper()
    token = os.environ.get(key)
    path = ROOT / ".nimbus.env"
    if not token and path.is_file():
        token = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line).get(key)
    if not token:
        sys.exit("Запустите make up или задайте " + key)
    base = os.environ.get("NIMBUS_DOMAIN_URL", "http://127.0.0.1:58001")
    return Request(base.rstrip("/") + "/account", headers={"Authorization": "Bearer " + token})


def vector(text):
    return Counter(word[i:i+3] for word in re.findall(r"\w+", text.lower())
                   for i in range(len(word) - 2))


def search(query):
    q = vector(query)
    matches = []
    for line, raw in enumerate((DATA / "knowledge.jsonl").read_text().splitlines(), 1):
        doc = json.loads(raw)
        if doc["status"] != "current" or doc["scope"] != "public":
            continue
        v = vector((doc["title"] + " ") * 4 + doc["text"])
        score = sum(q[t] * v[t] for t in q) / (math.hypot(*v.values()) or 1)
        if score:
            matches.append((score, line, doc))
    if not matches:
        return {}
    _, line, doc = max(matches)
    return {**doc, "source": f"data/knowledge.jsonl#L{line}"}


def upload_answer(question, account, document):
    plan = account["plan"]
    rule = re.search(r"\b" + re.escape(plan) + r"\s*—\s*(\d+) МиБ", document.get("text", ""))
    if document.get("document_id") != "upload_limits" or not rule:
        return f"Ваш тариф — {plan}. Уточнить лимит по найденному документу не удалось."
    limit = int(rule[1])
    size = re.search(r"(\d+(?:[.,]\d+)?)\s*(МиБ|ГиБ)\b", question, re.I)
    answer = f"У {account['name']} тариф {plan}. Максимальный размер файла — {limit} МиБ включительно."
    if size:
        mib = float(size[1].replace(",", ".")) * (1024 if size[2].lower() == "гиб" else 1)
        if mib > limit:
            answer += f" Файл {size[0]} превышает лимит. Уменьшите файл или измените тариф."
        else:
            answer += f" Файл {size[0]} укладывается в лимит одного файла."
    else:
        answer += " Каков размер файла в МиБ или ГиБ?"
    return answer + f" Источник: [{document['document_id']} v{document['version']}]({document['source']})."


TOOLS = []
for name, description, properties in [
    ("get_account", "Текущий тариф и квота организации пользователя", {}),
    ("get_ticket", "Посмотреть доступное обращение по номеру", {"ticket_id": {"type": "string"}}),
    ("prepare_ticket", "Подготовить черновик обращения для отдельного подтверждения пользователем",
     {"service_id": {"type": "string", "enum": ["upload", "search", "auth"]},
      "subject": {"type": "string"}, "description": {"type": "string"}}),
    ("get_service_status", "Проверить текущий статус сервиса в регионе организации. Загрузка файлов: upload.",
     {"service_id": {"type": "string", "enum": ["upload", "search", "auth"]}}),
    ("search_knowledge", "Найти действующее публичное правило NimbusDesk",
     {"query": {"type": "string", "description": "Поисковый запрос на русском"}}),
]:
    TOOLS.append({"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(properties), "additionalProperties": False}}})


def complete(messages):
    key = os.environ.get("OPENAI_API_KEY")
    providers = settings("llm")
    provider = os.environ.get("NIMBUS_LLM", providers["default_provider"])
    if provider not in ("openai", "ollama"):
        sys.exit(f"Неизвестный LLM-провайдер: {provider}")
    config = providers[provider]
    local = provider == "ollama"
    if not key and not local:
        sys.exit("Для режима --llm задайте OPENAI_API_KEY в окружении.")
    model = os.environ.get("OLLAMA_MODEL" if local else "OPENAI_MODEL", config["model"])
    payload = {"model": model,
               "messages": messages, "tools": TOOLS, "max_tokens": config["max_tokens"]}
    endpoint = config["endpoint"]
    headers = {"Content-Type": "application/json"}
    if not local:
        headers["Authorization"] = "Bearer " + key
    request = Request(endpoint + "/v1/chat/completions",
                      data=json.dumps(payload).encode(),
                      headers=headers)
    with urlopen(request, timeout=config["timeout_seconds"]) as response:
        return json.load(response)["choices"][0]["message"]


def read_domain(request):
    try:
        with urlopen(request, timeout=5) as response:
            return json.load(response)
    except HTTPError as exc:
        return {"error": "domain_http_error", "status": exc.code}
    except (IncompleteRead, ConnectionResetError):
        return {"error": "domain_response_lost"}
    except (URLError, TimeoutError):
        return {"error": "domain_unavailable"}


def domain_call(account_request, path, body=None):
    url = account_request.full_url.rsplit("/", 1)[0] + path
    headers = dict(account_request.header_items())
    headers["Content-Type"] = "application/json"
    data = json.dumps(body).encode() if body is not None else None
    return read_domain(Request(url, headers=headers, data=data))


def execute_tool(name, arguments, account_request, lookup=search):
    try:
        args = json.loads(arguments)
    except (ValueError, TypeError):
        return {"error": "invalid_arguments"}
    if name == "get_ticket" and isinstance(args, dict) and set(args) == {"ticket_id"}:
        ticket_id = args["ticket_id"]
        if isinstance(ticket_id, str) and re.fullmatch(r"T[a-zA-Z0-9]{1,64}", ticket_id):
            return domain_call(account_request, "/tickets/" + ticket_id)
    if name == "prepare_ticket" and isinstance(args, dict) and set(args) == {"service_id", "subject", "description"}:
        if (args["service_id"] in ("upload", "search", "auth")
                and isinstance(args["subject"], str) and 0 < len(args["subject"].strip()) <= 200
                and isinstance(args["description"], str) and 0 < len(args["description"].strip()) <= 4000):
            return domain_call(account_request, "/ticket-proposals", args)
    if name == "get_service_status" and isinstance(args, dict) and set(args) == {"service_id"}:
        service_id = args["service_id"]
        if service_id in ("upload", "auth", "search"):
            base = account_request.full_url.rsplit("/", 1)[0]
            request = Request(f"{base}/services/{service_id}/status", headers=dict(account_request.header_items()))
            return read_domain(request)
    if name == "get_account" and args == {}:
        account = read_domain(account_request)
        if "error" in account:
            return account
        used = account["storage_used_gib"]
        limit = account["storage_limit_gib"]
        free = max(0, limit - used)
        account["storage_free_gib"] = free
        account["storage_summary"] = f"Занято {used} ГиБ из {limit} ГиБ, свободно {free} ГиБ."
        return account
    if name == "search_knowledge" and isinstance(args, dict) and set(args) == {"query"}:
        query = args["query"]
        if isinstance(query, str) and 0 < len(query.strip()) <= 500:
            return lookup(query)
    return {"error": "unsupported_tool_or_arguments"}


def agent(question, account_request, model=complete, lookup=search):
    config = settings("agent")
    messages = [{"role": "system", "content": config["system_prompt"]},
        {"role": "user", "content": question}]
    sources = {}
    remaining = config["max_tool_calls"]
    for _ in range(config["max_steps"]):
        reply = model(messages)
        calls = reply.get("tool_calls") or []
        if not calls:
            answer = reply.get("content") or "Модель завершила запрос без ответа."
            if sources:
                answer = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", answer)
                answer += "\n\nДокументы из поиска: " + ", ".join(sources.values())
            return answer
        if len(calls) > remaining:
            break
        remaining -= len(calls)
        messages.append({"role": "assistant", "content": reply.get("content"), "tool_calls": calls})
        for call in calls:
            fn = call["function"]
            result = execute_tool(fn["name"], fn["arguments"], account_request, lookup)
            if fn["name"] == "search_knowledge":
                for doc in result.get("documents", [result]):
                    if "document_id" in doc:
                        label = f"{doc['document_id']} v{doc['version']}"
                        sources[label] = f"[{label}]({doc['source']})"
            print(json.dumps({"tool": fn["name"], "result": result}, ensure_ascii=False), file=sys.stderr)
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(result, ensure_ascii=False)})
    return "Достигнут лимит шагов агента."


def run(question, user, evidence, llm, retrieval="lexical"):
    lookup = search
    if retrieval != "lexical":
        from retrieval import Retriever
        engine = Retriever(rerank=retrieval == "candidate")

        def lookup(query):
            dense, ranked = engine.retrieve(query, user)
            results = ranked if retrieval == "candidate" else dense
            return {"documents": [{**doc, "score": score} for doc, score in results[:settings("retrieval")["top_k"]]]}

    request = account_api(user)
    if llm and not evidence:
        print(agent(question, request, lookup=lookup))
        return
    account = read_domain(request)
    if "error" in account:
        sys.exit(f"Ошибка HTTP API NimbusDesk: {account}")
    document = lookup(question)
    facts = {"get_account": account, "search_knowledge": document}
    print(json.dumps(facts, ensure_ascii=False, indent=2), flush=True)
    if evidence:
        return
    if not llm:
        print(upload_answer(question, account, document.get("documents", [document])[0]))
        return
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?")
    from uuid import UUID
    parser.add_argument("--confirm", type=UUID, metavar="PROPOSAL_ID")
    parser.add_argument("--user", choices=["alice", "anton", "olga", "boris"], default="alice")
    parser.add_argument("--evidence", action="store_true")
    parser.add_argument("--llm", action="store_true", help="Run the agent with OpenAI or local Ollama")
    parser.add_argument("--retrieval", choices=["lexical", "baseline", "candidate"], default=None)
    parser.add_argument("--session", default="default")
    parser.add_argument("--key")
    args = parser.parse_args()
    if args.confirm:
        if args.question:
            parser.error("Подтверждение выполняется отдельной командой")
        result = domain_call(account_api(args.user), f"/ticket-proposals/{args.confirm}/confirm", {})
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(int("error" in result))
    if not args.question:
        parser.error("Передайте вопрос или --confirm PROPOSAL_ID")
    if args.llm and not args.evidence:
        from dialog_client import send
        send(args.question, account_api(args.user), args.session, args.key, args.retrieval)
        sys.exit(0)
    run(args.question, args.user, args.evidence, args.llm, args.retrieval or "lexical")
