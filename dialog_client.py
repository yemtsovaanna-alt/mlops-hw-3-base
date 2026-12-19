import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def send(question, account, session, key, retrieval):
    from urllib.parse import quote
    base = os.getenv("NIMBUS_AGENT_URL", "http://127.0.0.1:58002")
    headers = dict(account.header_items())
    headers["Content-Type"] = "application/json"
    key = key or str(uuid4())
    print(f"idempotency_key={key}", flush=True)
    payload = dict(text=question, idempotency_key=key)
    if retrieval:
        payload["retrieval"] = retrieval
    req = Request(f"{base}/dialogs/{quote(session, safe='')}/messages", headers=headers,
                  data=json.dumps(payload).encode())
    try:
        response = urlopen(req, timeout=260)
    except HTTPError as exc:
        raise SystemExit(f"HTTP {exc.code}: {exc.read().decode()}")
    with response:
        kind = None
        for line in response:
            line = line.decode().rstrip()
            if line.startswith("event: "):
                kind = line[7:]
            if not line.startswith("data: "):
                continue
            data = json.loads(line[6:])
            if kind == "text":
                print(data["text"], end="", flush=True)
            else:
                print(f"\n{kind}: {data}", flush=True)
            if kind == "finish":
                if data["state"] != "completed":
                    raise SystemExit(1)
                return
    raise SystemExit("Поток прерван до события finish")
