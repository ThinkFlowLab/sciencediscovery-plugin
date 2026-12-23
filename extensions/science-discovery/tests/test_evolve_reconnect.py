"""E2E-EVOLVE-04: event sequence resume and reconnect without duplicates."""
import asyncio
import sys
import threading
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import experiment, programs, runtime_client as rt, runtime_server as server


class Reconnect(unittest.IsolatedAsyncioTestCase):
    async def test_task_step_sequence_resume(self):
        run = server.Run()
        state = dict(phase="x", nodes=[], calls=0)
        run.push(dict(index=0, score=0.5))
        run.push(dict(index=1, score=0.7))
        self.assertEqual([r["seq"] for r in run.events], [1, 2])

        async def done():
            await asyncio.sleep(0.05)
            return dict(runtimeVersion=rt.engines.VERSION, winner=1)

        run.task = asyncio.create_task(done())
        key = "seq-test-job"
        server.jobs[key] = run
        try:
            first = await server.task_step(key, since=0)
            self.assertEqual(first["status"], "running")
            self.assertEqual([p["seq"] for p in first["progress"]], [1, 2])
            second = await server.task_step(key, since=1)
            self.assertEqual([p["seq"] for p in second["progress"]], [2])
            await asyncio.sleep(0.1)
            final = await server.task_step(key, since=2)
            self.assertEqual(final["status"], "done")
            self.assertEqual(final["result"]["winner"], 1)
            self.assertEqual(final["progress"], [])
            # A reconnect after completion still receives the terminal result
            # and any events after the client's watermark.
            late = await server.task_step(key, since=1)
            self.assertEqual(late["status"], "done")
            self.assertEqual([p["seq"] for p in late["progress"]], [2])
            self.assertNotIn(key, server.jobs)
        finally:
            server.jobs.pop(key, None)
            server.finished_jobs.pop(key, None)
            if key in server.finished_jobs:
                server.finished_jobs.pop(key, None)

    async def test_legacy_progress_without_since_still_drains(self):
        run = server.Run()
        run.push(dict(index=0, score=0.1))

        async def wait():
            await asyncio.sleep(0.2)
            return dict(runtimeVersion=rt.engines.VERSION)

        run.task = asyncio.create_task(wait())
        key = "legacy-seq-job"
        server.jobs[key] = run
        try:
            out = await server.task_step(key)
            self.assertEqual([p["seq"] for p in out["progress"]], [1])
            out2 = await server.task_step(key)
            self.assertEqual(out2["progress"], [])
        finally:
            server.jobs.pop(key, None)
            server.finished_jobs.pop(key, None)

    async def test_run_job_reconnects_and_dedupes_events(self):
        entries = []

        @asynccontextmanager
        async def channel(*args):
            entries.append(1)
            yield object()

        emitted = []

        async def emit(record):
            emitted.append(record)

        step1 = dict(status="running", progress=[dict(index=0, score=0.5, seq=1)], requests={})
        step2 = ConnectionError("connection lost")
        step3 = dict(status="running", requests={}, progress=[
            dict(index=0, score=0.5, seq=1),
            dict(index=1, score=0.7, seq=2),
        ])
        final = dict(status="done", progress=[], result=dict(
            runtimeVersion=rt.engines.VERSION, winner=1, nodes=[]))
        rpc = AsyncMock(side_effect=[step1, step2, step3, final])
        submit_mock = AsyncMock(return_value=dict(job="one"))
        plan = dict(kind="codec", algorithm="puct", rounds=1)
        with patch.object(rt, "transport", channel), patch.object(
                rt, "submit", submit_mock
        ), patch.object(rt, "call", rpc), patch.object(rt, "RECONNECT_DELAY_SECONDS", 0):
            result = await rt.run_job("evolve_run", dict(plan=plan), object(), emit, threading.Event())
        self.assertEqual(result["winner"], 1)
        self.assertEqual(len(entries), 2)
        self.assertEqual([r["seq"] for r in emitted], [1, 2])
        self.assertEqual(submit_mock.await_count, 1)
        since = [c.kwargs.get("since") for c in rpc.await_args_list]
        self.assertEqual(since, [0, 1, 1, 2])

    async def test_run_job_exhausts_reconnect_attempts(self):
        entries = []

        @asynccontextmanager
        async def channel(*args):
            entries.append(1)
            yield object()

        rpc = AsyncMock(side_effect=ConnectionError("still down"))
        plan = dict(kind="codec", algorithm="puct", rounds=1)
        with patch.object(rt, "transport", channel), patch.object(
                rt, "submit", AsyncMock(return_value=dict(job="one"))
        ), patch.object(rt, "call", rpc), patch.object(rt, "RECONNECT_DELAY_SECONDS", 0):
            with self.assertRaises(programs.SearchDisconnected):
                await rt.run_job("evolve_run", dict(plan=plan), object(), AsyncMock(), threading.Event())
        self.assertEqual(len(entries), rt.RECONNECT_ATTEMPTS + 1)

    def test_record_progress_ignores_replayed_sequence(self):
        d = dict(kind="program", status="running", progress=[], checkpointSources={})
        experiment.record_progress(d, dict(type="expanded", index=1, score=0.5, seq=1))
        experiment.record_progress(d, dict(type="expanded", index=2, score=0.7, seq=2))
        experiment.record_progress(d, dict(type="expanded", index=1, score=0.5, seq=1))
        experiment.record_progress(d, dict(type="expanded", index=2, score=0.7, seq=2))
        self.assertEqual([p["seq"] for p in d["progress"]], [1, 2])
        self.assertEqual(d["progressSeq"], 2)
        # Events without a sequence (legacy) still append unchanged.
        experiment.record_progress(d, dict(type="evaluated", index=1, gateScore=0.6))
        self.assertEqual(len(d["progress"]), 3)


if __name__ == "__main__":
    unittest.main()
