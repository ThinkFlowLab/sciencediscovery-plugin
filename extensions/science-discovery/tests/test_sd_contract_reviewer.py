"""Contract tests derived from SD reviewer-specialist tests.

Covers staleness read semantics, cancellation of all queued/running tasks,
quiet/cooldown/coalescing/manual-latest queue rules and Quick evidence gaps.
The full SD Reviewer Specialist subagent/evidence gateways remain host-blocked
(see design/reviewer_parity.md).
"""
import os, sys, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import lab, quick_review, review_queue, reviewer


def version(ident, text="report", branch=0, **more):
    item = dict(id=ident, branch=branch, stage="report", file=None, turn="t"+str(ident),
                time="2026-12-20T00:00:00+00:00", text=text, sha=lab.digest(text),
                sources=[], citations=[], path=["Q"])
    item.update(more)
    return item


def review(v):
    return dict(id="job-1", versionId=v["id"], sha=v["sha"], level="quick",
                status="completed", model="local", decision="ACCEPT_AND_PROCEED",
                summary="ok", findings=[], formatChecks={"checks": [], "findings": []},
                notChecked=[])


class SDStalenessContract(unittest.TestCase):
    def test_a_review_of_an_outdated_artifact_version_reads_as_stale_history(self):
        v1, v2 = version(1), version(2, "report v2")
        v1["reviewer"] = review(v1)
        state = dict(active=0, versions=[v1, v2], branches=[dict(name="Q", notes=[])])
        marked = reviewer.current(v1, state=state)
        self.assertEqual(marked["status"], "stale")
        self.assertIs(marked["stale"], True)
        self.assertEqual(marked["staleSinceVersionId"], 2)
        self.assertEqual(marked["versionId"], 1)
        self.assertEqual(v1["reviewer"]["status"], "completed")

    def test_a_review_of_the_current_artifact_version_stays_current(self):
        v1, v2 = version(1), version(2, "report v2")
        v2["reviewer"] = review(v2)
        state = dict(active=0, versions=[v1, v2], branches=[dict(name="Q", notes=[])])
        self.assertEqual(reviewer.current(v2, state=state)["status"], "completed")
        self.assertNotIn("stale", reviewer.current(v2, state=state))

    def test_a_newer_version_of_a_different_artifact_does_not_make_a_review_stale(self):
        v1 = version(1)
        v1["reviewer"] = review(v1)
        other = version(2, "other", branch=1)
        state = dict(active=0, versions=[v1, other], branches=[dict(name="Q", notes=[]), dict(name="R", notes=[])])
        self.assertEqual(reviewer.current(v1, state=state)["status"], "completed")


class SDQueueContract(unittest.TestCase):
    def test_automatic_audit_is_durable_and_batches_latest_artifact_version(self):
        state = {"versions": [version(1), version(2, "v2")]}
        t1 = review_queue.admit_automatic(state, version(1), source_run="run-1", level="quick", now=100.0)
        self.assertEqual((t1["status"], t1["dueAt"]), ("queued", 160.0))
        t2 = review_queue.admit_automatic(state, version(2, "v2"), source_run="run-1", level="quick", now=110.0)
        self.assertEqual(t1["id"], t2["id"])
        self.assertEqual(len(state["review_tasks"]), 1)
        self.assertEqual([v["versionId"] for v in t2["versions"]], [2])

    def test_deep_audit_uses_quiet_window_and_cooldown(self):
        state = {"versions": [version(1)]}
        deep = review_queue.admit_automatic(state, version(1), source_run="r", level="deep", now=100.0)
        self.assertEqual(deep["dueAt"], 220.0)
        review_queue.finish_task(state, deep["id"], "completed", resultId="job",
                                 now=300.0)
        state["versions"].append(version(2, "v2"))
        nxt = review_queue.admit_automatic(state, version(2, "v2"), source_run="r2",
                                           level="deep", now=400.0)
        self.assertEqual(nxt["dueAt"], 600.0)

    def test_manual_audit_reviews_only_latest_report_and_preempts_automatic(self):
        state = {"versions": [version(1), version(2, "v2")]}
        review_queue.admit_automatic(state, version(1), source_run="r", level="quick", now=100.0)
        manual = review_queue.admit_manual(state, level="quick", now=200.0)
        self.assertEqual([v["versionId"] for v in manual["versions"]], [2])
        picked = review_queue.pick_next(state, now=200.0)
        self.assertEqual(picked["id"], manual["id"])
        self.assertEqual(picked["origin"], "manual")

    def test_cancelling_session_work_aborts_active_and_queued_tasks(self):
        state = {"versions": [version(1), version(2, "v2")]}
        a = review_queue.admit_automatic(state, version(1), source_run="r1", level="quick", now=10.0)
        b = review_queue.admit_manual(state, level="quick", now=10.0)
        review_queue.start_task(state, b["id"], now=11.0)
        self.assertEqual(review_queue.cancel(state), 2)
        self.assertEqual(a["status"], "cancelled")
        self.assertEqual(b["status"], "cancelled")
        self.assertEqual(review_queue.cancel(state), 0)

    def test_restart_requeues_running_tasks(self):
        state = {"versions": [version(1)]}
        t = review_queue.admit_manual(state, level="quick", now=10.0)
        review_queue.start_task(state, t["id"], now=11.0)
        self.assertEqual(review_queue.recover_interrupted(state, now=12.0), 1)
        self.assertEqual(t["status"], "queued")


class SDQuickEvidenceContract(unittest.TestCase):
    def test_uncited_report_exposes_claim_support_and_computation_gaps(self):
        text = "结果提升 10%。"
        task = dict(id="a"*32, toolCallId="c", artifactVersionId="version-1",
                    artifactContentHash=lab.digest(text), sourceRunId="r",
                    reviewLevel="quick")
        review_data = quick_review.check(task, "report.md", text, set())["review"]
        self.assertTrue(review_data["findings"])
        self.assertEqual(review_data["artifactVersionId"], "version-1")
        self.assertIn("claim_support", review_data["notChecked"])
        self.assertIn("computation", review_data["notChecked"])

    def test_citation_syntax_passes_but_declares_no_source_content_read(self):
        text = "结果 [1]。\n\n[1] LeCun 2015."
        task = dict(id="b"*32, toolCallId="c", artifactVersionId="version-1",
                    artifactContentHash=lab.digest(text), sourceRunId="r",
                    reviewLevel="quick")
        r = quick_review.check(task, "report.md", text, set())["review"]
        self.assertEqual(r["findings"], [])
        self.assertIn("citation", r["checks"])
        self.assertIn("claim_support", r["notChecked"])

    def test_quick_computation_check_and_runtime_result_fields(self):
        text = "响应率提升 10% [evidence1]。"
        task = dict(id="c"*32, toolCallId="c", artifactVersionId="version-1",
                    artifactContentHash=lab.digest(text), sourceRunId="r",
                    reviewLevel="quick")
        r = quick_review.check(task, "report.md", text, {"evidence1"})["review"]
        self.assertIn("computation", r["checks"])
        self.assertEqual(r["findings"], [])
        v = version(1)
        job = reviewer.start_job({}, v, "deep", "local")
        self.assertEqual(job["artifactVersionId"], "version-1")
        self.assertEqual(job["artifactContentHash"], v["sha"])
        self.assertEqual(job["artifactLogicalName"], "report.md")
        self.assertTrue(job["artifactId"].startswith("artifact-"))
        state = {"versions": [v]}
        task = review_queue.admit_manual(state, level="quick", now=1.0)
        self.assertTrue(task["checkpointMessageId"])
        self.assertEqual(task["feedbackPolicy"], "record")
