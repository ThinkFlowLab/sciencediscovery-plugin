import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import lab, quick_review, review_queue


def version(ident, text="report body", branch=0, stage="report", file=None, **more):
    item = dict(
        id=ident, branch=branch, stage=stage, file=file, turn="t" + str(ident),
        time="2026-12-20T00:00:00+00:00", text=text, sha=lab.digest(text),
        sources=[], citations=[], path=["Q"],
    )
    item.update(more)
    return item


class ReviewQueue(unittest.TestCase):
    def test_automatic_quick_and_deep_quiet_windows(self):
        state = {}
        task = review_queue.admit_automatic(
            state, version(1), source_run="run-1", level="quick", now=1000.0)
        self.assertEqual(task["status"], "queued")
        self.assertEqual(task["origin"], "artifact_registered")
        self.assertEqual(task["dueAt"], 1060.0)
        self.assertEqual(len(task["versions"]), 1)
        self.assertEqual(task["versions"][0]["versionId"], 1)
        self.assertEqual(task["versions"][0]["sha"], lab.digest("report body"))
        state2 = {}
        deep = review_queue.admit_automatic(
            state2, version(2), source_run="run-2", level="deep", now=1000.0)
        self.assertEqual(deep["dueAt"], 1120.0)

    def test_deep_automatic_cooldown_after_completed_deep(self):
        state = {}
        review_queue.admit_automatic(
            state, version(1), source_run="r1", level="deep", now=1000.0)
        task = state["review_tasks"][0]
        review_queue.finish_task(state, task["id"], "completed", resultId="job-1",
                                 now=2500.0)
        second = review_queue.admit_automatic(
            state, version(2, branch=1), source_run="r2", level="deep", now=2600.0)
        # quiet 120s vs cooldown 300s after finishedAt=2500 -> 2800
        self.assertGreaterEqual(second["dueAt"], 2800.0)
        self.assertEqual(second["dueAt"], 2800.0)

    def test_pending_automatic_task_merges_latest_versions_per_artifact(self):
        state = {}
        first = review_queue.admit_automatic(
            state, version(1), source_run="run-1", level="quick", now=1000.0)
        second = review_queue.admit_automatic(
            state, version(2), source_run="run-1", level="quick", now=1010.0)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(state["review_tasks"]), 1)
        self.assertEqual(second["versions"][0]["versionId"], 2)
        self.assertEqual(second["dueAt"], 1070.0)
        # a second artifact from the same source run joins the same task
        other = version(3, branch=1)
        merged = review_queue.admit_automatic(
            state, other, source_run="run-1", level="quick", now=1020.0)
        self.assertEqual(merged["id"], first["id"])
        self.assertEqual({v["versionId"] for v in merged["versions"]}, {2, 3})
        # duplicate of the same version does not create another task
        again = review_queue.admit_automatic(
            state, version(2), source_run="run-1", level="quick", now=1030.0)
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(len(state["review_tasks"]), 1)

    def test_manual_admits_only_latest_report_candidates_and_is_due_now(self):
        state = {"versions": [
            version(1, "old report"),
            version(2, "new report"),
            version(3, "analysis", stage="analysis"),
            version(4, "other", branch=1),
        ]}
        task = review_queue.admit_manual(state, level="deep", now=5000.0)
        self.assertEqual(task["origin"], "manual")
        self.assertEqual(task["status"], "queued")
        self.assertEqual(task["dueAt"], 5000.0)
        self.assertEqual([v["versionId"] for v in task["versions"]], [4, 2])

    def test_pick_next_prefers_manual_and_respects_not_before(self):
        state = {"versions": [version(1)]}
        auto = review_queue.admit_automatic(
            state, version(1), source_run="r1", level="quick", now=1000.0)
        manual = review_queue.admit_manual(state, level="quick", now=1000.0)
        picked = review_queue.pick_next(state, now=1060.0)
        self.assertEqual(picked["id"], manual["id"])
        self.assertIsNone(review_queue.pick_next(
            {"review_tasks": [dict(auto, dueAt=2000.0)]}, now=1500.0))

    def test_cancel_recover_and_refresh_targets(self):
        state = {"versions": [version(1, "report v1"), version(2, "report v2")]}
        task = review_queue.admit_automatic(
            state, version(1, "report v1"), source_run="r1", level="quick", now=10.0)
        self.assertEqual(review_queue.cancel(state, task["id"]), 1)
        self.assertEqual(task["status"], "cancelled")
        # restart turns running back to queued
        state = {"versions": [version(1, "report v1")]}
        task = review_queue.admit_manual(state, level="quick", now=20.0)
        review_queue.start_task(state, task["id"], now=21.0)
        self.assertEqual(task["status"], "running")
        self.assertEqual(review_queue.recover_interrupted(state, now=22.0), 1)
        self.assertEqual(task["status"], "queued")
        # refresh replaces an older target with the latest version
        state["versions"].append(version(2, "report v2"))
        changed = review_queue.refresh_targets(state, task)
        self.assertTrue(changed)
        self.assertEqual(task["versions"][0]["versionId"], 2)
        state["versions"] = [version(2, "report v2", cut=True)]
        review_queue.refresh_targets(state, task)
        self.assertEqual(task["status"], "superseded")

    def test_finish_task_persists_terminal_state(self):
        state = {"versions": [version(1)]}
        task = review_queue.admit_manual(state, level="quick", now=100.0)
        review_queue.start_task(state, task["id"], now=101.0)
        review_queue.finish_task(state, task["id"], "failed", error="timeout", now=105.0)
        self.assertEqual(task["status"], "failed")
        self.assertEqual(task["error"], "timeout")
        self.assertEqual(task["finishedAt"], 105.0)


class OfflineCitationPrecheck(unittest.TestCase):
    def test_recognizable_scholarly_identifiers_are_extracted(self):
        text = "See doi:10.1038/nature14539, PMID: 26017442 and (LeCun et al., 2015)."
        found = quick_review.scholarly_citations(text)
        self.assertIn("doi:10.1038/nature14539", found)
        self.assertIn("pmid:26017442", found)
        self.assertTrue(any("lecun" in item.casefold() for item in found))

    def test_reference_list_without_inline_marker_is_reported(self):
        task = dict(id="t"*32, toolCallId="c", artifactVersionId="version-1",
                    artifactContentHash=lab.digest("Report body.\n\n[1] LeCun 2015."),
                    sourceRunId="r", reviewLevel="quick")
        review = quick_review.check(
            task, "report.md", "Report body.\n\n[1] LeCun 2015.", set())["review"]
        self.assertTrue(any("参考文献条目" in f and "引用标记" in f
                            for f in review["findings"]))

    def test_inline_citation_and_doi_pass_identity_check(self):
        text = "结论 [1]。参见 doi:10.1038/nature14539。\n\n[1] LeCun 2015."
        task = dict(id="u"*32, toolCallId="c", artifactVersionId="version-1",
                    artifactContentHash=lab.digest(text), sourceRunId="r",
                    reviewLevel="quick")
        review = quick_review.check(task, "report.md", text, set())["review"]
        self.assertIn("citation_identity", review["checks"])
        self.assertFalse(any("引用标记" in f for f in review["findings"]))
