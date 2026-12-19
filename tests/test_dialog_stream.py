"""Integration check against make agent-api and a running local model."""
import json
import os
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from knowledge_db import connect
from upload_demo import account_api


@unittest.skipUnless(os.getenv("NIMBUS_TEST_STREAM") == "1", "requires live agent API")
class DialogStreamTest(unittest.TestCase):
    def test_disconnect_and_retry(self):
        session = str(uuid4())
        def post(text, key="cancel"):
            headers = dict(account_api("alice").header_items())
            headers["Content-Type"] = "application/json"
            return urlopen(Request(f"http://127.0.0.1:58002/dialogs/{session}/messages",
                                   headers=headers, data=json.dumps(dict(text=text,idempotency_key=key)).encode()), timeout=30)

        question = "У нас сейчас сбой загрузки?"
        with post(question) as stream:
            self.assertEqual(stream.readline().strip(), b"event: start")
            rid = json.loads(stream.readline()[6:])["request_id"]
            with self.assertRaises(HTTPError) as busy:
                post(question, "parallel")
            self.assertEqual(busy.exception.code, 409)
        with connect() as db:
            for _ in range(50):
                state, answer, calls = db.execute("SELECT state, answer, model_calls FROM agent_requests WHERE id=%s", (rid,)).fetchone()
                if state != "running":
                    break
                time.sleep(.1)
            self.assertEqual(state, "cancelled")
            self.assertIsNone(answer)
        with post(question) as replay:
            body = replay.read().decode()
            self.assertIn(rid, body)
            self.assertIn('"replay": true', body)
            self.assertNotIn("event: text", body)
        with self.assertRaises(HTTPError) as conflict:
            post("Другой текст")
        self.assertEqual(conflict.exception.code, 409)
