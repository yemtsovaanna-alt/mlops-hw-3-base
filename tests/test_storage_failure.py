import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import agent_api
from upload_demo import account_api


@unittest.skipUnless(os.getenv("NIMBUS_TEST_STREAM") == "1", "requires local PostgreSQL and domain API")
class StorageFailureTest(unittest.TestCase):
    def test_search_failure_ends_request_before_model(self):
        scope="storage-failure-"+uuid4().hex
        with TestClient(agent_api.app) as client, patch.object(agent_api,"retriever",side_effect=ConnectionError("offline")):
            response=client.post("/dialogs/"+scope+"/messages",headers=dict(account_api("alice").header_items()),
                                 json={"text":"Сколько версий файла хранится?", "retrieval":"baseline","idempotency_key":"first"})
            self.assertEqual(response.status_code,200)
            self.assertIn('"state": "error"',response.text)
            self.assertNotIn("event: text",response.text)
            with agent_api.connect() as db:
                row=db.execute("SELECT state, model_calls, answer FROM agent_requests WHERE session_id=%s",(scope,)).fetchone()
            self.assertEqual(row,("error",0,None))
