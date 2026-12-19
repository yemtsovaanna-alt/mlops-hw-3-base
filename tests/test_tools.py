import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from tools.package import package
from tools.summary import summarize
from upload_demo import execute_tool


class ToolTests(unittest.TestCase):
    def test_summary_excludes_unlabeled_and_counts_partial_hits(self):
        rows = [{"expected": "a, b", "baseline_hit": 1, "baseline_all": 0,
                 "candidate_hit": 1, "candidate_all": 1}, {"expected": ""}]
        report = summarize({"attempts": rows, "k": 3})
        self.assertIn("baseline: хотя бы один источник 1/1, все источники 0/1", report)
        self.assertIn("candidate: хотя бы один источник 1/1, все источники 1/1", report)

    def test_package_contains_runnable_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "submission.zip"
            package(output)
            with ZipFile(output) as archive:
                files = set(archive.namelist())
                self.assertIsNone(archive.testzip())
                self.assertTrue({"Makefile", "schema.sql", "configs/agent.yaml",
                                 "data/knowledge.jsonl", "tests/test_upload_agent.py"} <= files)
                self.assertFalse(any(".git/" in f or "__pycache__" in f for f in files))

    def test_invalid_tool_arguments_are_rejected(self):
        for name, args in [("search_knowledge", "{}"), ("get_account", "{"),
                           ("unknown", "{}")]:
            with self.subTest(name=name, args=args):
                self.assertIn("error", execute_tool(name, args, None))
