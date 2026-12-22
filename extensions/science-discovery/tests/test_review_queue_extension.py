import asyncio, json, os, sys, unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import extension as ui, lab, review_queue, reviewer


def report(ident=1, text="report body"):
    return dict(id=ident, branch=0, stage="report", file=None, turn="t"+str(ident),
                time="2026-12-20T00:00:00+00:00", text=text, sha=lab.digest(text),
                sources=[], citations=[], path=["Q"])


class QueueState:
    def __init__(self, value):
        self.values = {"research": deepcopy(value)}
        self.versions = {"research": 1}

    async def get(self, ref):
        if ref.key not in self.values:
            return SimpleNamespace(exists=False, version=0, value=None)
        return SimpleNamespace(exists=True, version=self.versions[ref.key],
                               value=deepcopy(self.values[ref.key]))

    async def set(self, ref, value, *, expected_version):
        current = self.versions.get(ref.key, 0)
        if expected_version != current:
            return SimpleNamespace(is_set=False)
        self.versions[ref.key] = current + 1
        self.values[ref.key] = deepcopy(value)
        return SimpleNamespace(is_set=True)


class QueueExtension(unittest.IsolatedAsyncioTestCase):
    def ops(self, state):
        return SimpleNamespace(
            session_context=SimpleNamespace(session_id="s1", metadata={"user_id": "u1"}),
            state=state,
            ui=SimpleNamespace(render=AsyncMock()),
        )

    def test_admit_review_tasks_respects_switch_level_and_report_scope(self):
        plugin = ui.Research()
        state = dict(automaticReviewEnabled=False, versions=[report()])
        self.assertEqual(plugin.admit_review_tasks(state, [report()], "r1"), 0)
        self.assertFalse(state.get("review_tasks"))
        state["automaticReviewEnabled"] = True
        state["automaticReviewLevel"] = "deep"
        self.assertEqual(plugin.admit_review_tasks(state, [report()], "r1"), 1)
        task = state["review_tasks"][0]
        self.assertEqual((task["reviewLevel"], task["origin"]), ("deep", "artifact_registered"))
        # non-report versions are ignored
        analysis = dict(report(2), stage="analysis")
        self.assertEqual(plugin.admit_review_tasks(state, [analysis], "r2"), 0)

    async def test_drain_runs_due_automatic_task_and_records_result(self):
        version = report()
        task = dict(id="task-1", origin="artifact_registered", reviewLevel="quick",
                    sourceRunId="r1", status="queued", createdAt=1.0, updatedAt=1.0,
                    dueAt=1.0, reviewIds=[],
                    versions=[dict(versionId=1, sha=version["sha"],
                                   artifactKey=review_queue._artifact_key(version))])
        state = dict(active=0, mode="report", branches=[dict(name="Q", notes=[])],
                     versions=[version], review_tasks=[task], page="versions",
                     detail="read", version=1, tools=[], mcp=None, seq=1)
        store = QueueState(state)
        ops = self.ops(store)
        fake = SimpleNamespace(invoke=AsyncMock(return_value=SimpleNamespace(
            finish_reason="stop",
            content=json.dumps({"decision": "ACCEPT_AND_PROCEED",
                                "summary": "通过", "findings": []}))))
        plugin = ui.Research()
        with patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}), \
                patch.object(reviewer.assist, "session_model", AsyncMock(return_value="local")), \
                patch.object(reviewer.assist, "configured_model", return_value=fake):
            ran = await plugin.drain_reviews(ops)
        self.assertEqual(ran, 1)
        saved = store.values["research"]
        self.assertEqual(saved["review_tasks"][0]["status"], "completed")
        self.assertTrue(saved["review_tasks"][0].get("resultId"))
        rv = saved["versions"][0]["reviewer"]
        self.assertEqual((rv["status"], rv["decision"]), ("completed", "ACCEPT_AND_PROCEED"))
        self.assertEqual(saved["versions"][0]["reviewer"]["sha"], version["sha"])
