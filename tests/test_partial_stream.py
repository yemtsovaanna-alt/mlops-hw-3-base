"""Simulate a provider connection breaking after the client receives text."""
import json
import os
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

import agent_api
from knowledge_db import connect
from upload_demo import account_api


class BrokenStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        chunk = {"choices": [{"delta": {"content": "Незавершённый фрагмент"}}]}
        yield ("data: " + json.dumps(chunk) + "\n\n").encode()
        raise httpx.ReadError("simulated disconnect")


def broken_response(request):
    return httpx.Response(200, stream=BrokenStream())


class PartialStreamTest(unittest.IsolatedAsyncioTestCase):
    async def test_no_retry_after_text(self):
        counts, fragments = {"calls": 0, "attempts": []}, []
        with patch.dict(os.environ, NIMBUS_LLM="ollama"), self.assertRaises(httpx.ReadError):
            async for kind, data in agent_api.generate([], None, None, counts, httpx.MockTransport(broken_response)):
                fragments.append((kind, data["text"]))
        self.assertEqual(fragments, [("text", "Незавершённый фрагмент")])
        self.assertEqual(counts["calls"], 1)
        self.assertEqual(counts["attempts"][0]["outcome"], "error")


@unittest.skipUnless(os.getenv("NIMBUS_TEST_STREAM") == "1", "requires PostgreSQL and test credentials")
class PartialDialogTest(unittest.TestCase):
    def test_partial_turn_excluded_from_next_prompt(self):
        session = str(uuid4())
        prompts = []

        def provider(request):
            prompts.append(json.loads(request.content)["messages"])
            if len(prompts) == 1:
                return broken_response(request)
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n')

        generate = partial(agent_api.generate, transport=httpx.MockTransport(provider))
        def send(client, key, text):
            response = client.post(f"/dialogs/{session}/messages", headers=dict(account_api("alice").header_items()),
                                   json={"text": text, "idempotency_key": key})
            response.raise_for_status()
            return [(frame.splitlines()[0][7:], json.loads(frame.splitlines()[1][6:]))
                    for frame in response.text.strip().split("\n\n")]

        with patch.dict(os.environ, NIMBUS_LLM="ollama"), patch.object(agent_api, "generate", generate), TestClient(agent_api.app) as client:
            frames = send(client, "first", "Первый вопрос")
            self.assertEqual([kind for kind, _ in frames], ["start", "text", "finish"])
            self.assertEqual(frames[1][1]["text"], "Незавершённый фрагмент")
            self.assertEqual(frames[-1][1], {"state": "error", "error": "ReadError"})
            self.assertEqual(len(prompts), 1)
            second = send(client, "second", "Второй вопрос")
            self.assertEqual(second[-1][1]["state"], "completed")
            self.assertEqual(len(prompts), 2)
            self.assertFalse(any(m.get("content") in ("Незавершённый фрагмент", "Первый вопрос") for m in prompts[1]))

        rid = frames[0][1]["request_id"]
        with connect() as db:
            state, answer, calls, attempts = db.execute(
                "SELECT state, answer, model_calls, provider_attempts FROM agent_requests WHERE id=%s", (rid,)).fetchone()
        self.assertEqual((state, answer, calls), ("error", None, 1))
        if path := os.getenv("NIMBUS_PARTIAL_TRACE"):
            Path(path).write_text(json.dumps(dict(scenario="simulated_partial_stream", request_id=rid, events=frames,
                state=state, saved_answer=answer, model_calls=calls, provider_attempts=attempts,
                partial_turn_in_next_prompt=False), ensure_ascii=False, indent=2))
