"""Diagnostic boundaries. Never include a script's output in an engine error."""
import unittest
from unittest.mock import AsyncMock, patch

from package.plugins.research import programs


class Diagnostics(unittest.TestCase):
    def test_only_known_categories_are_shared(self):
        for message, expected in [
            ("the evaluator wrote neither the result file", "SCIENCE_AGENT_RESULT"),
            ("what the evaluator wrote is not parsable JSON", "JSON 对象"),
            ("the JSON the evaluator wrote is not an object", "JSON 对象"),
            ("the evaluator did not report criterion", "metrics"),
            ("the evaluator ran for over 38s", "超时"),
            ("unknown failure", "检查脚本"),
        ]:
            with self.subTest(message=message):
                text = programs.evaluator_problem(message + ": private-user-output")
                self.assertIn(expected, text)
                self.assertNotIn("private-user-output", text)

    def test_baseline_error_has_a_stage(self):
        with patch.object(programs, "measure", side_effect=programs.ExperimentError("指标异常")):
            with self.assertRaisesRegex(programs.ExperimentError, "基线试跑失败。指标异常"):
                programs.probe({}, ["baseline", "script"])

    def test_invalid_canary_is_not_a_valid_measurement(self):
        with patch.object(programs, "measure", side_effect=[2, 2, 2]):
            with self.assertRaisesRegex(programs.ExperimentError, "valid=false"):
                programs.probe({}, ["baseline", "script"])

    def test_missing_result_only_exposes_fixed_labels(self):
        prefix = "the evaluator wrote neither the result file nor a result JSON on its output. "
        for why, hint in [
            ('It said:   File "/private/evaluate.py", line 2, in <module>\nModuleNotFoundError: private', "评估器第 2 行，ModuleNotFoundError"),
            ("it was killed outright (SIGKILL)", "SIGKILL"),
            ("it printed nothing and exited with code 0", "评估入口"),
            ("It said: private\nValueError: private", "ValueError"),
            ("It said: private", "SCIENCE_AGENT_RESULT"),
        ]:
            msg = programs.evaluator_problem(prefix + why)
            self.assertIn(hint, msg)
            self.assertNotIn("private", msg)

    def test_rebind_only_evaluator_before_any_measurement(self):
        old = dict(files=["base.py","score.py","next.py"], hashes=["manifest","base","old","next"],
                   kind="program", step=1, status="design")
        new = dict(old, hashes=["manifest","base","fixed","next"])
        self.assertTrue(programs.refreshed_evaluator(old, new))
        for key, val in [("status","running"),("step",2),("draft",True),("probe",{"value":0})]:
            self.assertFalse(programs.refreshed_evaluator(dict(old, **{key: val}), new))
        for i in (0,1,3):
            changed = list(new["hashes"])
            changed[i] = "changed"
            self.assertFalse(programs.refreshed_evaluator(old, dict(new, hashes=changed)))


class Recover(unittest.IsolatedAsyncioTestCase):
    async def test_revision_requires_new_approval(self):
        from package.plugins.research import experiment, runtime_client
        d = dict(kind="program", step=1, status="design", error="failed", input="task.json",
                 files=["base.py","score.py"], hashes=["manifest","base","old"])
        updated = dict(d, hashes=["manifest","base","new"])
        with patch.object(programs, "load", return_value=(updated, [])), patch.object(runtime_client, "one") as run:
            await experiment.forward(d, None)
        run.assert_not_called()
        self.assertEqual(d["hashes"], updated["hashes"])
        self.assertIn("尚未执行", d["error"])
        self.assertTrue(d["probeEpoch"])
        self.assertEqual(d["step"], 1)

    async def test_probe_transport_failure_names_the_stage(self):
        from package.plugins.research import experiment, runtime_client

        plan = dict(kind="program", step=1, status="design")
        for frozen_stage, one_stage, expected in [
            (
                "冻结输入",
                RuntimeError("ticket expired"),
                "隔离试跑失败（阶段：冻结输入）",
            ),
            (
                None,
                RuntimeError("MCP worker closed"),
                "隔离试跑失败（阶段：隔离试跑）",
            ),
        ]:
            d = dict(plan)
            with self.subTest(stage=expected):
                if frozen_stage:
                    with (
                        patch.object(
                            programs, "frozen",
                            AsyncMock(side_effect=RuntimeError(frozen_stage)),
                        ),
                        patch.object(runtime_client, "one") as run,
                    ):
                        await experiment.forward(d, None)
                        run.assert_not_called()
                else:
                    with (
                        patch.object(
                            programs, "frozen",
                            AsyncMock(return_value=["baseline", "script"]),
                        ),
                        patch.object(
                            runtime_client, "one",
                            AsyncMock(side_effect=one_stage),
                        ),
                    ):
                        await experiment.forward(d, None)
                self.assertIn(expected, d["error"])
                self.assertNotIn("ticket expired", d["error"])
                self.assertNotIn("MCP worker closed", d["error"])
                self.assertNotIn("probe", d)
