import json
import os
import unittest
from unittest.mock import patch

import httpx

from agent_api import generate


class ProviderRetryTest(unittest.IsolatedAsyncioTestCase):
    async def simulate(self, statuses, counts, output):
        def respond(request):
            status = statuses.pop(0)
            if status != 200:
                return httpx.Response(status, headers={"Retry-After": "0"})
            chunk = {"choices": [{"delta": {"content": "Готово."}, "finish_reason": "stop"}]}
            return httpx.Response(200, text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n")
        with patch.dict(os.environ, NIMBUS_LLM="ollama"):
            async for kind, data in generate([{"role": "user", "content": "Тест"}], None, None,
                                              counts, httpx.MockTransport(respond)):
                output.append((kind, data))

    async def test_recovers_once(self):
        counts, output = {"calls": 0, "attempts": []}, []
        await self.simulate([429, 200], counts, output)
        self.assertEqual(output, [("text", {"text": "Готово."})])
        self.assertEqual(counts["calls"], 2)
        self.assertEqual([(r["http_status"], r["outcome"]) for r in counts["attempts"]],
                         [(429, "retry"), (200, "ok")])

    async def test_repeated_429_stops(self):
        counts, output = {"calls": 0, "attempts": []}, []
        with self.assertRaises(httpx.HTTPStatusError):
            await self.simulate([429, 429], counts, output)
        self.assertEqual(output, [])
        self.assertEqual(counts["calls"], 2)
