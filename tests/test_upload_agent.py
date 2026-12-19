import json
import unittest

import secrets
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request

from upload_demo import ROOT, DATA, agent, execute_tool

@contextmanager
def account_api(user):
    state = json.loads((DATA / "service_state.json").read_text())
    identity = next(item for item in state["identities"] if item["user_id"] == user)
    account = next(item for item in state["accounts"] if item["tenant_id"] == identity["tenant_id"])
    token = secrets.token_urlsafe(32)

    class AccountHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/account":
                return self.send_error(404)
            if self.headers.get("Authorization") != "Bearer " + token:
                return self.send_error(403)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(account).encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), AccountHandler) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield Request(f"http://127.0.0.1:{server.server_port}/account",
                          headers={"Authorization": "Bearer " + token})
        finally:
            server.shutdown()
            worker.join()





class AgentTest(unittest.TestCase):
    def test_account_and_current_document_reach_model(self):
        def scripted(messages):
            if messages[-1]["role"] == "user":
                calls = []
                for name, args in [("get_account", {}), ("search_knowledge", {"query": "размер файла"})]:
                    calls.append({"id": name, "type": "function", "function": {
                        "name": name, "arguments": json.dumps(args)}})
                return {"tool_calls": calls}
            account, document = [json.loads(msg["content"]) for msg in messages[-2:]]
            self.assertEqual(account["plan"], "Team")
            self.assertEqual(account["storage_free_gib"], 20)
            self.assertEqual(account["storage_summary"], "Занято 480 ГиБ из 500 ГиБ, свободно 20 ГиБ.")
            self.assertEqual((document["document_id"], document["version"]), ("upload_limits", 2))
            return {"content": "Лимит превышен."}

        with account_api("alice") as request:
            self.assertIn("[upload_limits v2](data/knowledge.jsonl#L1)", agent("Можно загрузить 1500 МиБ?", request, scripted))
            self.assertIn("error", execute_tool("get_account", '{"tenant_id":"borealis"}', request))
