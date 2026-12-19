import os
import unittest
from unittest.mock import patch
from uuid import uuid4

import memory_store


@unittest.skipUnless(os.getenv("NIMBUS_TEST_MEMORY") == "1", "requires seeded PostgreSQL")
class MemoryStoreTest(unittest.TestCase):
    def test_owner_versions_and_deletion(self):
        alice = {"tenant_id": "test", "user_id": uuid4().hex}
        other = {**alice, "user_id": uuid4().hex}
        key = "system"
        with patch.object(memory_store, "vector", return_value=str([1] + [0] * 383)):
            try:
                self.assertEqual(memory_store.write(alice, key, "Linux")["version"], 1)
                self.assertEqual(memory_store.write(alice, key, "Linux")["version"], 1)
                self.assertEqual(memory_store.write(alice, key, "Windows")["version"], 2)
                self.assertEqual(memory_store.find(alice, "ОС")[0]["value"], "Windows")
                self.assertEqual(memory_store.find(other, "ОС"), [])
                memory_store.forget(alice, key)
                self.assertEqual(memory_store.find(alice, "ОС"), [])
            finally:
                with memory_store.connect() as db:
                    db.execute("DELETE FROM user_memory WHERE tenant_id=%s AND user_id=%s",
                               (alice["tenant_id"], alice["user_id"]))
