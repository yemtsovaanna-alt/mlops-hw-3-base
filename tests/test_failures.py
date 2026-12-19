import os
import unittest
from unittest.mock import patch

import httpx
from agent_api import generate


class FailureTest(unittest.IsolatedAsyncioTestCase):
    async def test_unavailable_model_retries_without_text(self):
        for failure in ("timeout","unavailable"):
            with self.subTest(failure=failure):
                def respond(request):
                    if failure=="timeout": raise httpx.ReadTimeout("simulated",request=request)
                    return httpx.Response(503)
                counts={"calls":0,"attempts":[]}
                with patch.dict(os.environ,NIMBUS_LLM="ollama"), self.assertRaises(httpx.HTTPError):
                    async for _ in generate([],None,None,counts,httpx.MockTransport(respond)):
                        self.fail("unexpected text")
                self.assertEqual(counts["calls"],2)

    def test_domain_unavailable_is_controlled(self):
        from urllib.error import URLError
        from urllib.request import Request
        from upload_demo import read_domain
        with patch("upload_demo.urlopen",side_effect=URLError("simulated")):
            self.assertEqual(read_domain(Request("http://localhost/account")),{"error":"domain_unavailable"})
