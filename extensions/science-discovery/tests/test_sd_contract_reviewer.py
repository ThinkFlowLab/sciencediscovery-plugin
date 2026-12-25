"""Contract tests derived from SD reviewer-specialist tests.

Covers staleness read semantics, cancellation of all queued/running tasks,
quiet/cooldown/coalescing/manual-latest queue rules and Quick evidence gaps.
The full SD Reviewer Specialist subagent/evidence gateways remain host-blocked
(see design/reviewer_parity.md).
"""
import json, os, sys, unittest
from pathlib import Path
from types import SimpleNamespace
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
        self.assertIn("claim_support", {x["check"] for x in review_data["notChecked"]})
        self.assertIn("computation", {x["check"] for x in review_data["notChecked"]})

    def test_citation_syntax_passes_but_declares_no_source_content_read(self):
        text = "结果 [1]。\n\n[1] LeCun 2015."
        task = dict(id="b"*32, toolCallId="c", artifactVersionId="version-1",
                    artifactContentHash=lab.digest(text), sourceRunId="r",
                    reviewLevel="quick")
        r = quick_review.check(task, "report.md", text, set())["review"]
        self.assertEqual(r["findings"], [])
        self.assertIn("citation", r["checks"])
        self.assertIn("claim_support", {x["check"] for x in r["notChecked"]})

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


class SDArtifactReviewRunFields(unittest.TestCase):
    def test_quick_result_declares_completeness_provenance_and_fingerprint(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        source = version(0, "source data", file="uploads/data.txt",
                         source_mime="text/plain")
        v = version(1, "结果提升 10% [sourcefile1]。",
                    file_claims=[dict(text="10%", aliases=["sourcefile1"])],
                    reference_schema=1,
                    inputs=[dict(id=0, sha=source["sha"], sourcefile=True,
                                 alias="sourcefile1")])
        state = dict(active=0, versions=[source, v], branches=[dict(name="Q", notes=[])])
        job = reviewer.start_job(state, v, "quick", "local", checkpoint_id="cp-1",
                                 session_id="session-1")
        self.assertEqual(job["checkpointId"], "cp-1")
        self.assertEqual(job["sessionId"], "session-1")
        async def invoke(messages):
            return SimpleNamespace(finish_reason="stop", content=json.dumps({
                "decision": "ACCEPT_AND_PROCEED", "summary": "ok", "findings": []}))
        model = SimpleNamespace(invoke=invoke)
        with patch.object(reviewer.assist, "configured_model", return_value=model):
            result = asyncio.run(reviewer.run_model(state, v, "quick", "local", job))
        self.assertEqual(result["checkpointId"], "cp-1")
        self.assertEqual(result["sessionId"], "session-1")
        self.assertEqual(result["reviewLevel"], "quick")
        self.assertEqual(result["completeness"],
                         {"required": [], "source": "none", "status": "unconfirmed"})
        self.assertTrue(result["reviewFingerprint"])
        self.assertTrue(result["provenanceRefs"])
        self.assertEqual(result["reviewerSpecialistVersion"], reviewer.REVIEWER_VERSION_QUICK)
        self.assertNotIn("smartStatus", result)
        self.assertTrue(all(isinstance(g, dict) and g.get("reason")
                            for g in result["notChecked"]))

    def test_deep_degradation_and_citation_tasks_are_explicit(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        v = version(1, "结果 [evidence1]。", sources=["note A"],
                    citations=[], file_claims=[dict(text="claim", aliases=["evidence1"])],
                    reference_schema=1)
        state = dict(active=0, versions=[v], branches=[dict(name="Q", notes=["note A"])])
        job = reviewer.start_job(state, v, "deep", "local", checkpoint_id="cp-2")
        async def invoke(messages):
            return SimpleNamespace(finish_reason="stop", content=json.dumps({
                "decision": "ACCEPT_AND_PROCEED", "summary": "ok", "findings": []}))
        with patch.object(reviewer.assist, "configured_model",
                          return_value=SimpleNamespace(invoke=invoke)):
            result = asyncio.run(reviewer.run_model(state, v, "deep", "local", job))
        self.assertEqual(result["smartStatus"], "inconclusive")
        self.assertEqual(result["smartDetail"]["code"], "SMART_SEMANTIC_INCONCLUSIVE")
        self.assertEqual(result["citationTasks"][0]["status"], "inconclusive")
        self.assertEqual(result["citationTasks"][0]["attempts"], 0)

    def test_completeness_evaluates_plugin_declared_deliverables(self):
        empty = version(3, "", file="out/empty.txt")
        state = dict(active=0, versions=[version(2, "data", file="out/data.txt"), empty],
                     branches=[dict(name="Q", notes=[])])
        v = version(1, "report", file="report.md",
                    requiredDeliverables=["report.md", "out/data.txt", "out/missing.csv"])
        state["versions"].append(v)
        comp = reviewer.completeness(state, v)
        self.assertEqual(comp["status"], "incomplete")
        self.assertEqual(comp["source"], "brief")
        self.assertEqual({x["path"]: x["state"] for x in comp["required"]},
                         {"report.md": "present", "out/data.txt": "present",
                          "out/missing.csv": "missing"})


class SDCheckpointFeedbackContract(unittest.TestCase):
    def test_finish_task_persists_checkpoint_content_and_read_only_feedback(self):
        v = version(1, "report", file="report.md")
        state = {"versions": [v]}
        task = review_queue.admit_manual(state, level="quick", now=10.0)
        result = {"id": "review-1", "artifactVersionId": "version-1",
                  "artifactLogicalName": "report.md", "decision": "REVISE_AND_RETRY",
                  "reviewLevel": "quick", "status": "completed",
                  "findings": [{"severity": "high", "issue": "缺少对照"}],
                  "notChecked": [{"check": "claim_support", "reason": "未读取来源"}],
                  "completeness": {"required": [], "source": "none",
                                   "status": "unconfirmed"}}
        review_queue.finish_task(state, task["id"], "completed", resultId="review-1",
                                 reviews=[result], session_id="session-1", now=20.0)
        self.assertEqual(task["feedbackPolicy"], "record")
        self.assertEqual(task["checkpointStatus"], "completed")
        self.assertIn("REVISION_REQUIRED", task["checkpointContent"])
        self.assertIn("Not checked: claim support", task["checkpointContent"])
        feedback = state["review_feedback"][0]
        self.assertEqual(feedback["policy"], "record")
        self.assertEqual(feedback["taskId"], task["id"])
        self.assertEqual(feedback["summary"], {"critical": 1, "inconclusive": 0,
                                               "warning": 0})
        self.assertEqual(feedback["findings"][0]["severity"], "critical")
        self.assertEqual(feedback["status"], "ready")


class SDReviewReuseAndDelivery(unittest.TestCase):
    def test_identical_completed_review_is_reused_by_fingerprint(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        v = version(1, "结果提升 10% [sourcefile1]。")
        state = dict(active=0, versions=[v], branches=[dict(name="Q", notes=[])])
        job1 = reviewer.start_job(state, v, "quick", "local", checkpoint_id="cp-1")
        async def invoke(messages):
            return SimpleNamespace(finish_reason="stop", content=json.dumps({
                "decision": "ACCEPT_AND_PROCEED", "summary": "ok", "findings": []}))
        with patch.object(reviewer.assist, "configured_model",
                          return_value=SimpleNamespace(invoke=invoke)):
            first = asyncio.run(reviewer.run_model(state, v, "quick", "local", job1))
        v["reviewer"] = first
        job2 = reviewer.start_job(state, v, "quick", "local", checkpoint_id="cp-2")
        called = []
        async def should_not_model(messages):
            called.append(True)
            raise AssertionError("model should not be called on reuse")
        with patch.object(reviewer.assist, "configured_model",
                          return_value=SimpleNamespace(invoke=should_not_model)):
            second = asyncio.run(reviewer.run_model(state, v, "quick", "local", job2))
        self.assertEqual(called, [])
        self.assertEqual(second["reusedFromReviewId"], first["id"])
        self.assertEqual(second["id"], job2["id"])
        self.assertEqual(second["decision"], "ACCEPT_AND_PROCEED")
        self.assertEqual(second["checkpointId"], "cp-2")
        self.assertEqual(second["reviewFingerprint"], first["reviewFingerprint"])

    def test_missing_deliverable_adds_sd_finding_and_requires_revision(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import patch
        v = version(1, "报告正文。", file="report.md",
                    requiredDeliverables=["report.md", "out/missing.csv"])
        state = dict(active=0, versions=[v], branches=[dict(name="Q", notes=[])])
        job = reviewer.start_job(state, v, "quick", "local")
        async def invoke(messages):
            return SimpleNamespace(finish_reason="stop", content=json.dumps({
                "decision": "ACCEPT_AND_PROCEED", "summary": "内容完整", "findings": []}))
        with patch.object(reviewer.assist, "configured_model",
                          return_value=SimpleNamespace(invoke=invoke)):
            result = asyncio.run(reviewer.run_model(state, v, "quick", "local", job))
        self.assertEqual(result["decision"], "REVISE_AND_RETRY")
        self.assertEqual(result["completeness"]["status"], "incomplete")
        finding = next(f for f in result["findings"]
                       if f["code"] == "DELIVERABLE_MISSING")
        self.assertEqual(finding["severity"], "critical")
        self.assertEqual(finding["status"], "open")
        self.assertIn("out/missing.csv", finding["message"])
        self.assertTrue(finding["evidenceRefs"])


class SDReplyCardContract(unittest.TestCase):
    def test_chat_report_review_renders_below_reply_from_reply_versions(self):
        from package.plugins.research import extension
        v = version(1, "报告正文", file=None)
        v["reviewer"] = dict(
            id="job-1", versionId=1, sha=v["sha"], level="quick",
            status="completed", decision="ACCEPT_AND_PROCEED",
            summary="报告结构完整", findings=[],
            formatChecks={"checks": [], "findings": []},
            notChecked=[{"check": "claim_support", "reason": "未读取来源"}],
            completeness={"required": [], "source": "none", "status": "unconfirmed"},
        )
        state = dict(active=0, mode="report", branches=[dict(name="Q", notes=[])],
                     versions=[v], last_reply="req-1", reply_version=1,
                     reply_versions={"req-1": 1}, reply_request=None)
        rendered = str(extension.reply_view(state, "req-1"))
        self.assertIn("Reviewer", rendered)
        self.assertIn("报告结构完整", rendered)
        self.assertIn("reviewer_run_quick_1_", rendered)
        self.assertEqual(extension.request_for_version(state, 1), "req-1")


class SDComposerReviewLevelContract(unittest.TestCase):
    def test_auto_review_level_menu_is_in_composer_controls(self):
        from package.plugins.research import extension
        state = extension.unpack(SimpleNamespace(exists=False))
        state.update(mode="report", automaticReviewLevel="deep", branches=[dict(name="Q", notes=[])])
        rendered = str(extension.composer_controls(state))
        self.assertIn("automatic_level", rendered)
        self.assertIn("自动审查·深度", rendered)
