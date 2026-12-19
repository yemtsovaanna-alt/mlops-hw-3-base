"""Reindex two versions in a private schema, leaving the published corpus intact."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


@unittest.skipUnless(os.getenv("NIMBUS_TEST_INDEX") == "1", "requires pgvector and local embedding model")
class IndexUpdateTest(unittest.TestCase):
    def test_seed_switches_version(self):
        from experiment import sandbox
        from knowledge_db import seed
        from retrieval import DATA, Retriever
        original=[json.loads(line) for line in (DATA/"knowledge.jsonl").read_text().splitlines()]
        with sandbox(), tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            (directory/"service_state.json").write_bytes((DATA/"service_state.json").read_bytes())
            with patch("retrieval.DATA", directory):
                for version in (1,2):
                    for row in original:
                        if row["document_id"]=="fixture_update":
                            row["status"]="obsolete"
                    original.append(dict(document_id="fixture_update",version=version,title="Версия инструкции X47",
                                         text=f"Поле контроля X47: вариант {version}.",status="current",
                                         scope="public",tenant_id=None,source_kind="manual"))
                    (directory/"knowledge.jsonl").write_text("\n".join(map(json.dumps,original)))
                    seed()
                    dense,_=Retriever(False).retrieve("Поле контроля X47, версия инструкции", "alice")
                    found=[doc["version"] for doc,score in dense if doc["document_id"]=="fixture_update"]
                    self.assertEqual(found,[version])
