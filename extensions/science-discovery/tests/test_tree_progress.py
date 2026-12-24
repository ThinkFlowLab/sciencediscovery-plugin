import unittest
from copy import deepcopy
from types import SimpleNamespace
from dataclasses import dataclass
from unittest.mock import AsyncMock, patch

from package.plugins.research import conversation, extension as ui


class StudyProgress(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = dict(mode="off", active=0, width=1, budget=100, depth=5,
                          branches=[dict(name="主问题", notes=[])])
        conversation.prepare(self.state, "研究树：比较求积误差", [])

    def test_running_controls_only_change_with_run_token(self):
        s = self.state
        s["idea_live"] = dict(token="fresh", message="正在启动研究")
        bar = str(ui.composer_controls(s))
        self.assertIn("it_stop_fresh", bar)
        self.assertIn("pick_off", bar)
        self.assertIn("it_board", bar)
        s["idea_live"]["message"] = "第 1 轮 · 3 节点"
        conversation.current(s)["research"] = dict(nodes=[dict(hypothesis="a")])
        self.assertEqual(bar, str(ui.composer_controls(s)))
        s["idea_live"]["token"] = "other"
        self.assertNotIn("it_stop_fresh", str(ui.composer_controls(s)))

    async def test_active_bar_has_no_progress_subscription(self):
        @dataclass
        class Input:
            target: object
            root: object = None

        ops = SimpleNamespace(session_context=SimpleNamespace(session_id="test", metadata={}))
        plugin = ui.Research()
        plugin.study_controls[plugin.sid(ops)] = "current"
        request = Input(SimpleNamespace(slot_id=ui.BAR))
        event = SimpleNamespace(event_input=request, event_type="ui.render")
        capture = AsyncMock()
        with patch.object(ui.recovery, "get", AsyncMock()) as read:
            await plugin.render(event, ops, capture)
            read.assert_not_awaited()
        self.assertIn("it_stop_current", str(capture.await_args.args[0].event_input.root))

    async def test_only_notebook_updates_between_start_and_stop(self):
        s = self.state
        s["chat_request"] = "message"
        snapshot = SimpleNamespace(exists=True, version=1, value=deepcopy(s))
        ops = SimpleNamespace(session_context=SimpleNamespace(session_id="test", metadata={}))
        plugin = ui.Research()
        renders = []

        async def save(ops, key, value, *, expected_version):
            self.assertEqual(expected_version, snapshot.version)
            snapshot.value = deepcopy(value)
            snapshot.version += 1

        async def render(ops, targets):
            renders.append(targets)
            if targets == [(ui.PANEL, "notebook")]:
                plugin.stops[plugin.sid(ops)].set()

        execute = AsyncMock()

        with patch.object(ui.recovery, "get", AsyncMock(return_value=snapshot)), \
             patch.object(ui.recovery, "put", save), \
             patch.object(ui.assist, "session_model", AsyncMock(return_value="test")), \
             patch.object(ui.assist, "configured_model", return_value=None), \
             patch.object(ui.ideas, "execute", execute), \
             patch.object(plugin, "render_targets", render):
            await plugin.run_study(ops, s, "once")

        execute.assert_not_awaited()
        full = [(ui.BAR, "mode"), (ui.PANEL, "notebook"), (ui.AFTER, "message")]
        self.assertEqual(renders, [full, [(ui.PANEL, "notebook")], full])
        self.assertNotIn("idea_live", snapshot.value)
        self.assertIn("已暂停", snapshot.value["chat_note"])
        self.assertFalse(plugin.study_controls)
        self.assertFalse(plugin.jobs)
        self.assertFalse(plugin.stops)

