import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import agent_api
from upload_demo import account_api


@unittest.skipUnless(os.getenv("NIMBUS_TEST_MEMORY") == "1", "requires database and domain service")
class MemoryHistoryTest(unittest.TestCase):
    def setUp(self):
        from experiment import sandbox
        self.enterContext(sandbox())

    def test_removed_preference_does_not_return_via_same_dialog(self):
        session="forget-test-"+uuid4().hex
        key="regression-"+uuid4().hex
        observed=[]
        async def model(messages,account,lookup,counts):
            observed.append(messages.copy())
            yield "text", {"text":"ПРИМЕР-СТАРОГО-ФАКТА" if len(observed)==1 else "Нет сведений."}
        headers=dict(account_api("anton").header_items())
        with TestClient(agent_api.app) as api, patch.object(agent_api,"generate",model), patch("memory_store.vector",return_value=str([1]+[0]*383)):
            try:
                self.assertEqual(api.put("/memory/"+key,headers=headers,json={"value":"ПРИМЕР-СТАРОГО-ФАКТА"}).status_code,200)
                payload={"text":"Какое предпочтение?","retrieval":"lexical","idempotency_key":"one"}
                api.post("/dialogs/"+session+"/messages",headers=headers,json=payload).raise_for_status()
                api.delete("/memory/"+key,headers=headers).raise_for_status()
                payload["idempotency_key"]="two"
                api.post("/dialogs/"+session+"/messages",headers=headers,json=payload).raise_for_status()
                self.assertIn("ПРИМЕР-СТАРОГО-ФАКТА",str(observed[0]))
                self.assertNotIn("ПРИМЕР-СТАРОГО-ФАКТА",str(observed[1]))
            finally:
                with agent_api.connect() as db:
                    db.execute("DELETE FROM user_memory WHERE user_id='anton' AND memory_key=%s",(key,))
