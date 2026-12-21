"""Evolve memory plugin UI and tools: panel controls, toggle, clear, tool args."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import (
    agent_tools,
    evolve_memory as mem,
    experiment,
    extension as ui,
    setup_sd,
)


def make_job(change="改进线索", score=0.88, winner=1):
    return dict(algorithm="puct", winner=winner, nodes=[
        dict(index=0, score=0.5), dict(index=winner, score=score, changeSummary=change),
    ])


class MemoryUI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = setup_sd.STATE_DIR
        setup_sd.STATE_DIR = Path(self.tmp.name)
        self.addCleanup(lambda: setattr(setup_sd, "STATE_DIR", self.old))
        self.state = dict(mode="evolve", page="evolve", active=0,
                          branches=[dict(name="Q", notes=[])])
        self.design = experiment.create(self.state, "优化排序", {
            "algorithm": "puct", "memory": True, "memoryTask": "ui-task",
        })
        self.design.update(step=2, status="design", kind="text", seed="原稿",
                           rubric="标准", scaleMax=10)

    def test_panel_and_bar_render_memory_controls(self):
        mem.on_run_finished(self.design, job=make_job())
        panel = str(ui.view(ui.PANEL, self.state))
        self.assertIn("任务记忆", panel)
        self.assertIn("已开启", panel)
        self.assertIn("已记录 1 条", panel)
        self.assertIn("清除任务记忆", panel)
        bar = str(ui.composer_controls(self.state))
        self.assertIn("ed_memory", bar)
        self.assertIn("ed_memory_clear_", bar)
        self.assertIn("任务记忆", bar)
        self.design["memory"]["enabled"] = False
        panel_off = str(ui.view(ui.PANEL, self.state))
        self.assertIn("关闭", panel_off)
        self.assertNotIn("清除任务记忆", panel_off) if mem.entries_count(self.design) == 0 else None

    def test_toggle_persists_to_design_and_next_design(self):
        self.assertTrue(ui.update(self.state, "ed_memory", None))
        self.assertFalse(self.design["memory"]["enabled"])
        self.assertTrue(ui.update(self.state, "ed_memory", None))
        self.assertTrue(self.design["memory"]["enabled"])
        # With no design the toggle carries into the next created design.
        fresh = dict(mode="off", active=0, branches=[dict(name="Q", notes=[])])
        self.assertTrue(ui.update(fresh, "ed_memory", None))
        self.assertTrue(fresh.get("next_memory"))
        d = experiment.create(fresh, "下一个任务", {"algorithm": "puct"})
        self.assertTrue(d["memory"]["enabled"])

    def test_clear_button_requires_current_task_token(self):
        mem.on_run_finished(self.design, job=make_job())
        token = mem.task_key(mem.task_id_for(self.design))[:12]
        self.assertFalse(ui.update(self.state, "ed_memory_clear_wrong", None))
        self.assertTrue(mem.load_summary(self.design))
        self.assertTrue(ui.update(self.state, "ed_memory_clear_" + token, None))
        self.assertEqual(mem.load_summary(self.design), "")
        panel = str(ui.view(ui.PANEL, self.state))
        self.assertIn("已记录 0 条", panel)
        self.assertNotIn("清除任务记忆", panel)

    async def test_clear_tool_and_create_tool_args(self):
        ops = NS(tool=NS(register=AsyncMock()))
        await agent_tools.register(ops)
        cards = {call.args[0].card.name: call.args[0].card for call in ops.tool.register.await_args_list}
        self.assertIn("clear_evolve_memory", cards)
        create_props = cards["create_evolve_run"].input_params["properties"]
        self.assertIn("memory", create_props)
        self.assertIn("memoryTaskId", create_props)
        call = NS(tool_name="create_evolve_run", arguments=json.dumps(
            dict(algorithm="puct", statement="目标", memory=True, memoryTaskId="ui-task")))
        parsed = agent_tools._event_arguments(call, "create_evolve_run")
        self.assertTrue(parsed["memory"])
        self.assertEqual(parsed["memoryTaskId"], "ui-task")

        # Invoke clear_evolve_memory through the tool dispatcher.
        mem.on_run_finished(self.design, job=make_job())
        snap = NS(exists=True, value=self.state, version=1)

        async def save(key, value, expected_version):
            snap.value = value
            snap.version += 1

        turn_ops = NS(
            session_context=NS(session_id="mem-ui", metadata={}),
            state=NS(get=AsyncMock(return_value=snap), set=save),
            tool=NS(register=AsyncMock()),
        )
        host = ui.Research()
        host.inflight[host.sid(turn_ops)] = dict(user_query="清除任务记忆", request_id="r1")
        result = await agent_tools.invoke(host, turn_ops, "clear_evolve_memory", {"taskId": "ui-task"})
        self.assertTrue(result["cleared"])
        self.assertEqual(mem.load_summary(self.design), "")
        bad = await agent_tools.invoke(host, turn_ops, "clear_evolve_memory", {"taskId": "x" * 121})
        self.assertIn("error", bad)
        mem.on_run_finished(self.design, job=make_job())
        current = await agent_tools.invoke(host, turn_ops, "clear_evolve_memory", {})
        self.assertTrue(current["cleared"])
        self.assertEqual(current["taskId"], "ui-task")
        empty_ops = NS(
            session_context=NS(session_id="other", metadata={}),
            state=NS(get=AsyncMock(return_value=NS(exists=False, value={}, version=0)), set=save),
            tool=NS(register=AsyncMock()),
        )
        host.inflight[host.sid(empty_ops)] = dict(user_query="清除任务记忆", request_id="r2")
        missing = await agent_tools.invoke(host, empty_ops, "clear_evolve_memory", {})
        self.assertIn("error", missing)


if __name__ == "__main__":
    unittest.main()
