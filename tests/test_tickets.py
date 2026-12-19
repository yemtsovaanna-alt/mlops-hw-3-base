"""Run against the local Compose service with NIMBUS_TEST_DOMAIN=1."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor

from upload_demo import account_api, domain_call, execute_tool


@unittest.skipUnless(os.getenv("NIMBUS_TEST_DOMAIN") == "1", "requires running NimbusDesk API")
class TicketIntegrationTest(unittest.TestCase):
    def test_confirm_retries_and_permissions(self):
        from knowledge_db import connect
        alice, anton, boris, olga = map(account_api, ("alice", "anton", "boris", "olga"))
        self.assertEqual(domain_call(alice, "/tickets/T100")["ticket_id"], "T100")
        draft = execute_tool("prepare_ticket", json.dumps({
            "service_id": "upload", "subject": "Проверка повтора", "description": "Загрузка медленная"
        }), alice)
        proposal = draft["proposal_id"]
        path = f"/ticket-proposals/{proposal}/confirm"
        self.assertEqual(domain_call(anton, path, {})["status"], 404)
        with connect() as db:
            count_sql = "SELECT count(*) FROM tickets WHERE proposal_id=%s"
            self.assertEqual(db.execute(count_sql, (proposal,)).fetchone()[0], 0)
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda _: domain_call(alice, path, {}), range(4)))
        ticket = replies[0]
        self.assertTrue(all(reply == ticket for reply in replies))
        self.assertEqual(domain_call(alice, path, {}), ticket)
        with connect() as db:
            self.assertEqual(db.execute(count_sql, (proposal,)).fetchone()[0], 1)
        route = "/tickets/" + ticket["ticket_id"]
        self.assertEqual(domain_call(alice, route), ticket)
        self.assertEqual(domain_call(olga, route), ticket)
        for reader in (anton, boris):
            self.assertEqual(domain_call(reader, route)["status"], 404)

    def test_new_turn_invalidates_only_its_pending_draft(self):
        from uuid import uuid4
        alice = account_api("alice")
        session = uuid4().hex
        alice.add_header("X-Dialog", session)
        draft = domain_call(alice, "/ticket-proposals", dict(service_id="upload",subject="Первоначальный текст",description="Проверка изменения"))
        route = f"/ticket-proposals/{draft['proposal_id']}/confirm"
        self.assertEqual(domain_call(alice, "/dialogs/" + session + "/advance", {}), {"ok": True})
        self.assertEqual(domain_call(alice, route, {})["status"], 409)
