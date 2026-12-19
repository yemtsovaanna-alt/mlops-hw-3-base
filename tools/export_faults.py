"""Export simulator traces through the regular authenticated SSE endpoint."""
import json
import os
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

import agent_api
from tests.test_partial_stream import broken_response
from upload_demo import ROOT, account_api


def export(name, responses):
    events = iter(responses)
    transport = httpx.MockTransport(lambda req: next(events)(req))
    model = partial(agent_api.generate, transport=transport)
    headers = dict(account_api("alice").header_items())
    with patch.dict(os.environ, NIMBUS_LLM="ollama"), patch.object(agent_api, "generate", model), TestClient(agent_api.app) as client:
        res = client.post("/dialogs/fault-"+str(uuid4())+"/messages", headers=headers,
                          json={"text":"Тест надёжности", "idempotency_key":"first","retrieval":"lexical"})
        res.raise_for_status()
        frames = [json.loads(line[6:]) for line in res.text.splitlines() if line.startswith("data: ")]
        trace = client.get("/traces/"+frames[0]["request_id"],headers=headers).json()
        trace.update(fault=name, provider="local HTTP simulator", client_events=frames)
        path=ROOT/"reports"/("trace-"+name+".json")
        path.write_text(json.dumps(trace,ensure_ascii=False,indent=2))
        return trace


if __name__=="__main__":
    def success(req):
        return httpx.Response(200,text='data: {"choices":[{"delta":{"content":"Готово."}}]}\n\ndata: [DONE]\n\n')
    recovered=export("429",[lambda req:httpx.Response(429),success])
    aborted=export("partial",[broken_response])
    assert [a["http_status"] for a in recovered["attempts"]]==[429,200]
    assert recovered["state"]=="completed" and aborted["state"]=="error"
    print("Трассы подтверждены",recovered["request_id"],aborted["request_id"])
