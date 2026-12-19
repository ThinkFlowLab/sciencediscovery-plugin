"""SD custom_script budget and checkpoint invariants."""
from contextlib import asynccontextmanager
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import experiment, extension, programs, runtime_client as rt


class ProgramBudget(unittest.IsolatedAsyncioTestCase):
    def test_merge_only_relaxes_budget_stop_and_restores_gate_on_failure(self):
        from dataclasses import dataclass
        from package.plugins.research.sciencediscovery_evolve import cancellation as c
        from package.plugins.research.sciencediscovery_evolve.puct_engine import _merge_domain

        @dataclass(frozen=True)
        class Domain:
            evaluate: object

        for cause in (c.BUDGET, c.DISCONNECT, c.USER, c.WALL_CLOCK, "unknown"):
            with self.subTest(cause=cause):
                gate = c.StopGate()
                observed = []

                def evaluate(code, shards):
                    observed.append((code, shards, gate(), gate.is_set()))
                    raise ValueError

                original = Domain(evaluate)
                aggregator = _merge_domain(original, gate)
                gate.stop(cause=cause)
                with self.assertRaises(ValueError):
                    aggregator.evaluate("code", (2, 3))
                self.assertEqual(observed, [("code", (2, 3), cause != c.BUDGET, True)])
                self.assertTrue(gate())
                self.assertIs(original.evaluate, evaluate)

    def test_engine_event_preserves_finite_submicro_measurements(self):
        from package.plugins.research.sciencediscovery_evolve import events
        raw = {"mae": 1.0443295114098694e-08, "bad": float("inf")}
        event = events.evaluated(1, .9, {}, raw_criteria=raw)
        self.assertEqual(event["rawCriteria"], {"mae": raw["mae"]})
        node = {}
        programs.retain_measurement(node, event, {"metric": "mae"})
        self.assertEqual(node["gateValue"], raw["mae"])

    def test_raw_measurements_not_inferred_from_normalized_rewards(self):
        d = dict(kind="program", metric="mae", direction="minimize", probe=dict(value=.125))
        baseline = {}
        programs.retain_measurement(baseline, dict(type="seeded"), d)
        self.assertEqual(extension.programs_measurement(d, baseline), "试跑 MAE ↓  0.125")
        for value, rendered in [(0,"0"), (1.04321e-9,"1.04321e-09"), (100,"100")]:
            n = {"score": 1}
            programs.retain_measurement(n, dict(type="evaluated",rawCriteria=dict(mae=value)), d)
            self.assertEqual(extension.programs_measurement(d,n), "复评 MAE ↓  "+rendered)
        for raw in (None, {}, {"mse":123}, {"mae":float("nan")}, {"mae":True}):
            n = {"score": 1}
            programs.retain_measurement(n, dict(type="evaluated",rawCriteria=raw), d)
            self.assertEqual(extension.programs_measurement(d,n), "")

    def test_expanded_plan_requires_current_confirmation(self):
        plan = dict(kind="program", algorithm="puct", step=3, local=False,
                    id="trial", status="design", rounds=3, model="session",
                    metric="loss", direction="minimize")
        standard = extension.checkpoint_token(plan)
        self.assertIn("16,000", programs.describe(plan))
        self.assertIn("提高预算", str(extension.checkpoint(plan)))
        plan.update(extended=True)
        increased = extension.checkpoint_token(plan)
        self.assertNotEqual(standard, increased)
        self.assertIn("96,000", programs.describe(plan))
        self.assertIn("恢复标准预算", str(extension.checkpoint(plan)))
        self.assertNotEqual(increased, extension.checkpoint_token(dict(plan, rounds=6)))
        plan.update(algorithm="openevolve")
        self.assertNotEqual(increased, extension.checkpoint_token(plan))
        self.assertIn("128,000", programs.describe(plan))
        self.assertIn("900 秒", programs.describe(plan))
        self.assertFalse(experiment.design_edit("为什么要提高预算", "program"))
        self.assertTrue(experiment.design_edit("恢复标准预算", "program"))
        for other in (dict(plan, local=True), dict(plan, kind="codec"), dict(plan, kind="text")):
            self.assertNotIn("limits", programs.model_options(other))
            self.assertEqual(programs.budget(other)["modelTimeoutSeconds"], 120)

    async def simulate(self, usage, steps):
        @asynccontextmanager
        async def channel(*args):
            yield object()

        events = [dict(status="running", requests={str(n): ["private"]}) for n in range(steps)]
        events.append(dict(status="done", result={"runtimeVersion": rt.engines.VERSION}))
        plan = dict(kind="program", algorithm="openevolve", rounds=steps, extended=True)
        answer = AsyncMock(return_value=dict(content="candidate", tokens=usage))
        self.answer = answer
        with patch.object(rt, "transport", channel), patch.object(
            rt, "submit", AsyncMock(return_value=dict(job="one"))
        ), patch.object(rt, "call", AsyncMock(side_effect=events)), patch.object(
            rt, "model_answer", answer
        ):
            return await rt.run_job("evolve_run", dict(plan=plan), object(),
                                    AsyncMock(), threading.Event())

    async def test_reported_usage_is_not_reserved_ceiling(self):
        out = await self.simulate(16_500, 7)
        self.assertEqual(out["modelTokens"], 115_500)
        self.assertEqual(out["budget"]["maxTokensPerCall"], 128_000)
        self.assertEqual(self.answer.await_args.args[-1], 900)
        out = await self.simulate(None, 3)
        self.assertIsNone(out["modelTokens"])

    async def test_never_launch_fifth_full_request_without_budget(self):
        for usage in (None, 127_000):
            with self.assertRaisesRegex(programs.ExperimentError, "剩余预算"):
                await self.simulate(usage, 5)
            self.assertEqual(self.answer.await_count, 4)

    async def test_stream_requires_finish_keeps_usage_and_skips_reasoning(self):
        from types import SimpleNamespace

        async def chunks(messages):
            yield SimpleNamespace(reasoning_content="private", finish_reason="null")
            yield SimpleNamespace(content="def f():")
            yield SimpleNamespace(content=" pass", finish_reason="stop")
            yield SimpleNamespace(usage_metadata={"total_tokens": 620}, finish_reason="null")

        model = SimpleNamespace(stream=chunks)
        self.assertEqual(await rt.model_answer(model, [], 900, streaming=True),
                         {"content": "def f(): pass", "tokens": 620})

    async def test_stream_never_evaluates_partial_output_or_retries(self):
        from types import SimpleNamespace

        for reason in ("length", "null", "content_filter", "tool_calls"):
            closed = []

            async def chunks(messages):
                try:
                    yield SimpleNamespace(content="partial", finish_reason=reason)
                finally:
                    closed.append(True)

            model = SimpleNamespace(stream=chunks, invoke=AsyncMock())
            with self.assertRaises(programs.ExperimentError) as err:
                await rt.model_answer(model, [], 900, streaming=True)
            self.assertNotIn("partial", str(err.exception))
            self.assertEqual(closed, [True])
            model.invoke.assert_not_called()

    async def test_custom_run_cap_changes_approval_and_never_raises_limits(self):
        state = dict(active=0, mode="evolve", branches=[{}])
        d = experiment.create(state, "beta")
        d.update(kind="program", step=3, status="design", algorithm="puct", extended=True,
                 rounds=3, model="session", metric="mae", direction="minimize")
        initial = extension.checkpoint_token(d)
        self.assertFalse(await experiment.message(state, "总预算 1 token 可以吗", [], None))
        for value in ("0", "600001", "20000000000000", "95999"):
            await experiment.message(state, f"总预算 {value} token", [], None)
            await experiment.forward(d, None)
            self.assertEqual(d["step"], 3)
            self.assertIn("总预算", d["error"])
        self.assertTrue(await experiment.message(state, "总预算 96000 token", [], None))
        self.assertNotEqual(initial, extension.checkpoint_token(d))
        self.assertEqual(experiment.summary(d)["budget"]["maxTokens"], 96000)
        self.assertIn("余额不足", programs.describe(d))
        await experiment.message(state, "改用 OpenEvolve", [], None)
        await experiment.forward(d, None)
        self.assertEqual(d["step"], 3)
        await experiment.message(state, "总预算 128000", [], None)
        await experiment.forward(d, None)
        self.assertEqual(d["step"], 4)
        self.assertEqual(d["status"], "running")
        for value in (0, 999999, True, 16000.5):
            with self.assertRaises(programs.ExperimentError):
                programs.budget(dict(d, tokenBudget=value))

    async def test_budget_refusal_uses_control_message_instead_of_cancelling(self):
        events = [dict(status="running", requests={"a": []}),
                  dict(status="running", requests={"b": []}),
                  dict(status="done", result={"stop": "budget_exhausted", "runtimeVersion": rt.engines.VERSION})]
        rpc = AsyncMock(side_effect=events)
        answer = AsyncMock(return_value=dict(content="candidate", tokens=43))
        plan = dict(kind="program", rounds=2, algorithm="puct", tokenBudget=16000)
        @asynccontextmanager
        async def channel(*args):
            yield object()
        with patch.object(rt, "transport", channel), patch.object(
            rt, "submit", AsyncMock(return_value=dict(job="one"))
        ), patch.object(rt, "call", rpc), patch.object(rt, "model_answer", answer):
            result = await rt.run_job("evolve_run", dict(plan=plan), object(),
                                      AsyncMock(), threading.Event())
        answer.assert_awaited_once()
        self.assertEqual(result["modelTokens"], 43)
        self.assertFalse(rpc.await_args.kwargs["cancel"])
        self.assertEqual(rpc.await_args.kwargs["replies"], {"b": {"budgetExhausted": True}})

    def test_rollout_workers_and_integer_limits(self):
        for size, workers in ((1, 1), (12, 3), (40, 8), (35, 7)):
            self.assertEqual(programs.parallelism(size, workers), workers)
            for i in range(5):
                units = programs.RolloutPlan().plan(workers, i, ["a", "b", "c", "d"])
                self.assertEqual(len(units), workers)
                self.assertTrue(all(u.keys for u in units))
                self.assertEqual({k for u in units for k in u.keys}, set("abcd"))
        for size, workers in ((True, 1), (8, True), (8, 2.0), (12, 0), (40, 9),
                              (41, 1), (6, 2), (39, 8), (40, 7)):
            with self.assertRaises(programs.ExperimentError):
                programs.parallelism(size, workers)

    async def test_parallel_reapproval_and_reservation(self):
        state = dict(active=0, mode="evolve", branches=[{}])
        d = experiment.create(state, "beta")
        d.update(kind="program", step=3, status="design", algorithm="puct", extended=True,
                 rounds=3, model="session", metric="mae", direction="minimize")
        self.assertFalse(experiment.design_edit("为什么要并行 2", "program"))
        for text in ("41次扩展", "40次扩展", "并行 9", "并行 7", "并行 8"):
            await experiment.message(state, text, [], None)
            if text == "40次扩展":
                prev = extension.checkpoint_token(d)
                continue
            await experiment.forward(d, None)
            self.assertEqual(d["status"], "design")
            self.assertTrue(d["error"])
        self.assertNotEqual(prev, extension.checkpoint_token(d))
        self.assertIn("并行预留", d["error"])
        await experiment.message(state, "恢复标准预算", [], None)
        await experiment.forward(d, None)
        self.assertEqual((d["workers"], d["rounds"], d["status"]), (8, 40, "running"))

    def test_program_size_is_utf8_source_not_markdown(self):
        source = "中" * 4000
        wrapped = "```python\n" + source + "\n```"
        self.assertEqual(programs.program_reply(wrapped), wrapped)
        for over in (source + "a", wrapped + "\nextra", "```python\n" + source + "a\n```"):
            with self.assertRaises(programs.OversizedCandidate):
                programs.program_reply(over)

    async def test_oversized_batch_member_does_not_discard_others_or_hide_usage(self):
        from types import SimpleNamespace

        async def stream(messages):
            yield SimpleNamespace(content="x" * messages[0], finish_reason="stop")
            yield SimpleNamespace(usage_metadata={"total_tokens": 11}, finish_reason="null")

        @asynccontextmanager
        async def channel(*args):
            yield object()

        rpc = AsyncMock(side_effect=[
            dict(status="running", requests={"a": [64001], "b": [12001], "c": [4], "d": [7]}),
            dict(status="done", result=dict(runtimeVersion=rt.engines.VERSION)),
        ])
        plan = dict(kind="program", rounds=16, workers=4, algorithm="puct", extended=True)
        with patch.object(rt, "transport", channel), patch.object(
            rt, "submit", AsyncMock(return_value=dict(job="one"))
        ), patch.object(rt, "call", rpc):
            result = await rt.run_job("evolve_run", dict(plan=plan), SimpleNamespace(stream=stream),
                                      AsyncMock(), threading.Event())
        self.assertEqual(result["modelTokens"], 44)
        self.assertEqual(rpc.await_args.kwargs["replies"], {
            "a": dict(oversized=True, tokens=11), "b": dict(oversized=True, tokens=11),
            "c": dict(content="xxxx", tokens=11), "d": dict(content="xxxxxxx", tokens=11),
        })

    async def test_split_batch_reserves_two_slots(self):
        events = [dict(status="running", requests={key: []}) for key in "abcd"]
        events.append(dict(status="done", result={"stop": "budget_exhausted", "runtimeVersion": rt.engines.VERSION}))
        rpc = AsyncMock(side_effect=events)
        answer = AsyncMock(return_value=dict(content="candidate", tokens=3))
        plan = dict(kind="program", rounds=8, workers=2, algorithm="puct", tokenBudget=32000)
        @asynccontextmanager
        async def channel(*args):
            yield object()
        with patch.object(rt, "transport", channel), patch.object(
            rt, "submit", AsyncMock(return_value=dict(job="one"))
        ), patch.object(rt, "call", rpc), patch.object(rt, "model_answer", answer):
            result = await rt.run_job("evolve_run", dict(plan=plan), object(),
                                      AsyncMock(), threading.Event())
        self.assertEqual(answer.await_count, 2)
        self.assertEqual(result["modelTokens"], 6)
        expected = dict(slots=2, perCall=16000, required=32000, remaining=31994)
        self.assertEqual(experiment.search_summary(result)["blockedReservation"], expected)
        self.assertEqual(rpc.await_args.kwargs["replies"], {"d": {"budgetExhausted": True}})


class ProgramStopTests(unittest.TestCase):
    def setUp(self):
        self.job = dict(stop="target_reward", attempts=1, metric="mae", direction="minimize",
                        winner=1, id="first", version=2, scorecard="hash",
                        nodes=[dict(index=0, score=.9),dict(index=1, score=1., gateValue=1.25e-17)])

    def test_target_report_does_not_infer_zero(self):
        note = experiment.target_note(self.job)
        self.assertIn("达到目标", note)
        self.assertIn("1.25e-17", note)
        self.assertEqual(experiment.target_note(dict(self.job, stop="")), "")
        self.assertEqual(experiment.target_note(dict(self.job, stop="budget_exhausted")), "")
        for value in (None, float("nan"), False, 0):
            self.job["nodes"][1]["gateValue"] = value
            self.assertNotIn("原值", experiment.target_note(self.job))

    def test_previous_run_matches_exact_job_and_does_not_duplicate_stop(self):
        old = dict(kind="program", status="done", result="留出测试完成。", version=2,
                   jobId="first", scorecard="hash")
        state = dict(experiments=[self.job])
        record = experiment.historical_summary(state, old)
        self.assertEqual(experiment.historical_summary(state, record), record)
        self.assertEqual(record["attempts"], 1)
        self.assertEqual(record["stopReason"], "target_reward")
        self.assertIn("1.25e-17", record["result"])
        self.assertNotIn("stopReason", old)
        self.assertEqual(experiment.historical_summary(dict(experiments=[]), old), old)
