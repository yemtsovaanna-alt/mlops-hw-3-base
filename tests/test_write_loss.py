"""Drop an actual HTTP connection after the confirmed write has committed."""
import json
import os
import unittest
from http.client import IncompleteRead
from urllib.request import Request, urlopen

from upload_demo import account_api, domain_call


@unittest.skipUnless(os.getenv("NIMBUS_TEST_DOMAIN") == "1", "requires pgvector and domain environment")
class LostWriteTest(unittest.TestCase):
    def test_wire_loss_after_commit(self):
        from experiment import sandbox, fault_proxy
        from knowledge_db import connect
        with sandbox():
            user=account_api("alice")
            draft=domain_call(user,"/ticket-proposals",dict(subject="Wire test",service_id="upload",description="Test"))
            path="/ticket-proposals/"+draft["proposal_id"]+"/confirm"
            fault_proxy.truncate=True
            fault_proxy.armed=True
            try:
                req=Request(user.full_url.rsplit("/",1)[0]+path,data=b"{}",headers=dict(user.header_items()))
                with self.assertRaises(IncompleteRead):
                    with urlopen(req,timeout=5) as response:
                        response.read()
            finally:
                fault_proxy.truncate=False
                fault_proxy.armed=False
            with connect() as db:
                ticket_id,=db.execute("SELECT id FROM tickets WHERE proposal_id=%s",(draft["proposal_id"],)).fetchone()
            for _ in range(2):
                self.assertEqual(domain_call(user,path,{})["ticket_id"],ticket_id)
            with connect() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM tickets WHERE proposal_id=%s",
                                            (draft["proposal_id"],)).fetchone()[0],1)
