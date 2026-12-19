import os
import unittest


@unittest.skipUnless(os.getenv("NIMBUS_TEST_INDEX") == "1", "requires seeded pgvector")
class AccessIndexTest(unittest.TestCase):
    def test_private_docs_and_obsolete_versions(self):
        from retrieval import Retriever
        index = Retriever(False)
        for user in ("alice","boris","olga"):
            with self.subTest(user=user):
                docs,_=index.retrieve("Памятка оператора Aurora очередь эскалации",user)
                actor=index.identities[user]
                for doc,score in docs:
                    self.assertEqual(doc["status"],"current")
                    if doc["scope"]!="public": self.assertEqual(doc["tenant_id"],actor["tenant_id"])
                    if doc["scope"]=="operator": self.assertEqual(actor["role"],"operator")
                if user=="olga":
                    self.assertIn("aurora_operator_note",[d["document_id"] for d,s in docs])
