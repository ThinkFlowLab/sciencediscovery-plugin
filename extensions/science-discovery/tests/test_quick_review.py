import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import quick_review as quick, lab, recovery


class QuickReview(unittest.TestCase):
    def setUp(self):
        self.v = dict(id=1, file="reports/test.md", request_id="r1",
                      text="Original", sha=lab.digest("Original"))
        self.state = dict(automaticReviewEnabled=True)
        self.turn = {}
        quick.receipt(self.turn, "abc", json.dumps(dict(version_id="version-1", unchanged=False,
                                                       path=self.v["file"], sha256=self.v["sha"])))

    def admit(self):
        return quick.admit(self.state, [self.v], self.turn)

    def test_scope_and_deduplication(self):
        self.assertEqual(quick.admit({}, [self.v], self.turn), [])
        self.assertEqual(quick.admit(self.state, [self.v], {}), [])
        self.v["file"] = "other.md"
        self.assertEqual(self.admit(), [])
        self.v["file"] = "reports/test.md"
        self.assertEqual(self.admit(), [self.v])
        self.assertEqual(self.admit(), [])
        job = self.v["quick_task"]
        self.assertEqual(job["toolCallId"], "abc")
        self.assertEqual(job["dueAt"] - job["createdAt"], 60)

    def test_citations_and_limits(self):
        self.admit()
        def report(text, aliases=()):
            task = dict(self.v["quick_task"], artifactContentHash=lab.digest(text))
            return quick.check(task, "test.md", text, set(aliases))["review"]
        self.assertEqual(report("plain text")["decision"], "SKIPPED")
        self.assertTrue(report("10% [sourcefile1]")["findings"])
        self.assertTrue(report("A [1].")["findings"])
        review = report("10% [sourcefile1]", ["sourcefile1"])
        self.assertEqual(review["findings"], [])
        self.assertIn("claim_support", {x["check"] for x in review["notChecked"]})
        self.assertIn("computation", {x["check"] for x in review["notChecked"]})
        self.assertEqual(report("inline `[1]`")["decision"], "SKIPPED")

    def test_integrity_and_replay(self):
        self.admit()
        task = self.v["quick_task"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "job.json"
            quick._run(path, task, "test.md", "changed", set())
            self.assertEqual(quick.result(path, task)["task"]["status"], "failed")
            quick._run(path, task, "test.md", self.v["text"], set())
            data = quick.result(path, task)
            self.assertEqual(data["task"]["reviewIds"], [data["review"]["id"]])
            with self.assertRaises(ValueError):
                quick.result(path, dict(task, sourceRunId="other"))
            data["review"]["toolCallId"] = "other"
            recovery.write(path, data)
            with self.assertRaises(ValueError):
                quick.result(path, task)
