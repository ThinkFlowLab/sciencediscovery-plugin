"""Reviewer staleness across versions and stopping a running review."""
import asyncio
import json
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import extension as ui
from package.plugins.research import lab, reviewer


def result_for(v, decision="ACCEPT_AND_PROCEED"):
    return dict(
        id="job-1", versionId=v["id"], sha=v["sha"], level="quick",
        status="completed", model="local", startedAt=1.0, finishedAt=2.0,
        elapsed=1.0, decision=decision, summary="ok", findings=[],
        formatChecks={"checks": [], "findings": []}, notChecked=[],
    )


def version(ident, text, branch=0, stage="report", file=None, **more):
    item = dict(
        id=ident, branch=branch, stage=stage, file=file, turn="t" + str(ident),
        time="2026-12-20T00:00:0" + str(ident) + "+00:00", text=text,
        sha=lab.digest(text), sources=[], citations=[], path=["Q"],
    )
    item.update(more)
    return item


class Staleness(unittest.TestCase):
    def test_newer_version_of_same_artifact_marks_old_review_stale(self):
        first = version(1, "report v1")
        first["reviewer"] = result_for(first)
        second = version(2, "report v2")
        state = dict(active=0, versions=[first, second],
                     branches=[dict(name="Q", notes=[])])
        current = reviewer.current(first, state=state)
        self.assertEqual(current["status"], "stale")
        self.assertEqual(current["staleSinceVersionId"], 2)
        self.assertEqual(current["decision"], "ACCEPT_AND_PROCEED")

    def test_current_version_and_other_branches_stay_current(self):
        first = version(1, "report v1")
        first["reviewer"] = result_for(first)
        other_branch = version(2, "other branch report", branch=1)
        state = dict(active=0, versions=[first, other_branch],
                     branches=[dict(name="Q", notes=[]), dict(name="R", notes=[])])
        self.assertEqual(reviewer.current(first, state=state)["status"], "completed")
        second = version(3, "report v2")
        state["versions"].append(second)
        newer = reviewer.current(second, state=state)
        self.assertIsNone(newer)

    def test_declared_artifact_chain_uses_artifact_root(self):
        first = version(1, "declared v1", artifact_root=1, file="reports/r.md")
        first["reviewer"] = result_for(first)
        # A new declared version continues the same artifact chain.
        second = version(2, "declared v2", artifact_root=1, file="reports/r.md")
        state = dict(active=0, versions=[first, second],
                     branches=[dict(name="Q", notes=[])])
        self.assertEqual(reviewer.current(first, state=state)["status"], "stale")
        self.assertEqual(
            reviewer.current(first, state=state)["staleSinceVersionId"], 2)

    def test_changed_same_version_content_still_stale_without_state(self):
        first = version(1, "report v1")
        first["reviewer"] = result_for(first)
        first["text"] = "changed"
        self.assertEqual(reviewer.current(first)["status"], "stale")

    def test_history_keeps_at_most_three_results(self):
        state = dict(active=0, branches=[dict(name="Q", notes=[])], versions=[])
        v = version(1, "report")
        state["versions"].append(v)
        for i in range(5):
            job = dict(result_for(v), id="job-" + str(i), status="running")
            v["reviewer"] = job
            if i:
                reviewer.save_result(state, 1, v["sha"], "job-" + str(i),
                                     dict(result_for(v), id="job-" + str(i)))
        self.assertLessEqual(len(v.get("reviewer_history", [])), 3)
        self.assertEqual(v["reviewer"]["id"], "job-4")

    def test_cancelled_result_keeps_binding_and_safe_text(self):
        v = version(1, "report")
        job = dict(reviewer.start_job({}, v, "deep", "local"))
        result = reviewer.cancelled_result(job, "用户已停止审查。")
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual((result["versionId"], result["sha"]), (v["id"], v["sha"]))
        self.assertEqual(result["error"], "用户已停止审查。")


class StopRunningReview(unittest.IsolatedAsyncioTestCase):
    async def test_stop_button_cancels_running_review_and_persists_status(self):
        state = dict(
            active=0, branches=[dict(name="Q", notes=[])],
            versions=[], mode="report", page="versions",
            detail="read", version=1, tools=[], mcp=None,
        )
        v = version(1, "report text [evidence1]")
        state["versions"].append(v)
        saved = deepcopy(state)
        holder = dict(version=1)

        async def get(ref):
            return SimpleNamespace(exists=True, version=holder["version"],
                                   value=json.loads(json.dumps(saved)))

        async def put(ref, value, *, expected_version):
            if expected_version != holder["version"]:
                return SimpleNamespace(is_set=False)
            holder["version"] += 1
            saved.clear()
            saved.update(json.loads(json.dumps(value)))
            return SimpleNamespace(is_set=True)

        ops = SimpleNamespace(
            session_context=SimpleNamespace(session_id="s1", metadata={"user_id": "u1"}),
            state=SimpleNamespace(get=get, set=put),
            ui=SimpleNamespace(render=AsyncMock()),
        )
        started = asyncio.Event()

        async def slow_invoke(messages):
            started.set()
            await asyncio.Event().wait()

        fake = SimpleNamespace(invoke=slow_invoke)
        plugin = ui.Research()
        target = ui.RenderTarget("s1", ui.PANEL, ui.PKG, "notebook")
        with patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}), \
                patch.object(reviewer.assist, "session_model", AsyncMock(return_value="local")), \
                patch.object(reviewer.assist, "configured_model", return_value=fake):
            running = asyncio.create_task(
                plugin.run_reviewer(ops, state, v, "deep", target))
            await asyncio.wait_for(started.wait(), 2)
            job_id = next(iter(plugin.reviewer_jobs))
            click = SimpleNamespace(
                event_input=SimpleNamespace(
                    target=target,
                    payload={"action_id": "reviewer_stop_" + job_id},
                )
            )
            await plugin.handle(click, ops, AsyncMock(return_value=SimpleNamespace(accepted=True)))
            self.assertTrue(await asyncio.wait_for(running, 2))
        saved_review = saved["versions"][0]["reviewer"]
        self.assertEqual(saved_review["status"], "cancelled")
        self.assertEqual(saved_review["versionId"], 1)
        self.assertEqual(saved_review["sha"], v["sha"])
        self.assertEqual(plugin.reviewer_jobs, {})
        self.assertEqual(plugin.reviewer_stops, {})
        self.assertEqual(plugin.reviewer_busy, set())
