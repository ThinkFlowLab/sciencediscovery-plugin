"""Evolve is a first-level right-panel tab with a persistent task entry."""
import json
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jiuwenswarm.extensions_v2.webui.schema import validate_root
from package.plugins.research import diagram, experiment, extension as ui

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads(
    (ROOT / "package/plugins/research/manifest.json").read_text(encoding="utf-8")
)


def walk(node):
    yield node
    for child in getattr(node, "children", ()) or ():
        yield from walk(child)


def buttons(root):
    return {
        node.events["ui.click"]["id"]: node
        for node in walk(root)
        if getattr(node, "component", "") == "Button"
        and isinstance(getattr(node, "events", None), dict)
        and "ui.click" in node.events
    }


@dataclass
class Input:
    target: object
    root: object = None


class EvolvePanelLayout(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = ui.unpack(NS(exists=False))
        self.state.update(mode="evolve", page="evolve", active=0)
        self.design = experiment.create(self.state, "改写摘要并保持原意")
        self.design.update(step=2, status="design", auto=False)

    def test_manifest_declares_first_level_evolve_panel(self):
        item = next(
            i for i in MANIFEST["ui"]["items"] if i["id"] == "evolve"
        )
        self.assertEqual(item["slot"], ui.PANEL)
        self.assertEqual(item["instanceKey"], "evolve")
        self.assertEqual(item["renderer"], {"kind": "webui-tree"})
        card = next(
            i for i in MANIFEST["ui"]["items"] if i["id"] == "evolveTask"
        )
        self.assertEqual(card["slot"], ui.ABOVE)
        self.assertEqual(card["instanceKey"], "evolveTask")
        self.assertEqual(card["renderer"], {"kind": "webui-tree"})

    def test_standalone_panel_has_own_title_and_no_notebook_navigation(self):
        root = ui.view(ui.PANEL, self.state, standalone=True)
        self.assertEqual(root.component, "Panel")
        self.assertEqual(root.props["title"], "Evolve")
        text = str(root)
        self.assertIn("实验进展", text)
        self.assertNotIn("科研笔记", text)
        self.assertNotIn("page_tree", text)
        self.assertNotIn("page_evolve", text)

    def test_notebook_navigation_no_longer_nests_evolve(self):
        for page in ("tree", "evolve"):
            with self.subTest(page=page):
                root = ui.view(ui.PANEL, dict(self.state, page=page))
                self.assertEqual(root.props["title"], "科研笔记")
                self.assertNotIn("page_evolve", str(root))
                self.assertNotIn("Evolve", [n.props.get("value") for n in walk(root) if n.component == "Button"])
                self.assertIn("page_tree", str(root))

    async def test_render_evolve_instance_uses_dedicated_panel(self):
        snapshot = NS(exists=True, version=1, value=self.state)
        ops = NS(session_context=NS(session_id="layout", metadata={}))
        plugin = ui.Research()
        request = Input(ui.RenderTarget("layout", ui.PANEL, ui.PKG, "evolve"))
        event = NS(event_input=request, event_type="ui.render")
        capture = AsyncMock(return_value=NS(status="delivered"))
        with patch.object(ui.recovery, "get", AsyncMock(return_value=snapshot)):
            await plugin.render(event, ops, capture)
        root = capture.await_args.args[0].event_input.root
        self.assertEqual(root.component, "Panel")
        self.assertEqual(root.props["title"], "Evolve")
        self.assertIn("实验进展", str(root))
        self.assertNotIn("科研笔记", str(root))

    async def test_ready_renders_all_evolve_panel_instances(self):
        plugin = ui.Research()
        plugin.open_reader = AsyncMock()

        async def ready(instance):
            ops = NS(ui=NS(render=AsyncMock()))
            event = NS(event_input=NS(
                target=NS(
                    session_id="layout",
                    slot_id=ui.PANEL,
                    package_id=ui.PKG,
                    instance_key=instance,
                )
            ))
            await plugin.ready(event, ops, AsyncMock(return_value=NS(status="ok")))
            return [c.args[0].target.instance_key for c in ops.ui.render.await_args_list]

        self.assertEqual(await ready("evolve"), ["evolve"])
        self.assertEqual(await ready("notebook"), ["notebook"])
        self.assertEqual(await ready(""), ["notebook", "evolve"])
        plugin.open_reader.assert_awaited_once()

    async def test_ready_renders_task_card_above_composer(self):
        plugin = ui.Research()
        ops = NS(ui=NS(render=AsyncMock()))
        event = NS(event_input=NS(
            target=NS(
                session_id="layout",
                slot_id=ui.ABOVE,
                package_id=ui.PKG,
                instance_key="evolveTask",
            )
        ))
        await plugin.ready(event, ops, AsyncMock(return_value=NS(status="ok")))
        target = ops.ui.render.await_args.args[0].target
        self.assertEqual((target.slot_id, target.instance_key), (ui.ABOVE, "evolveTask"))

    def test_task_card_survives_exit_and_opens_evolve_panel(self):
        self.design.update(status="running", step=4)
        self.state["mode"] = "off"
        above = ui.view(ui.ABOVE, self.state)
        self.assertTrue(validate_root(above).ok)
        text = str(above)
        self.assertIn("程序演进实验", text)
        self.assertIn("改写摘要并保持原意", text)
        self.assertIn("搜索中", text)
        self.assertIn("ed_board", text)
        board = buttons(above)["ed_board"]
        self.assertEqual(board.props.get("openPanel"), "evolve")
        self.assertNotIn("ed_yes_", text)
        self.assertNotIn("程序演进实验", str(ui.view(ui.BAR, self.state)))

    def test_task_card_hidden_while_design_checkpoint_is_pending(self):
        self.state["experiments"] = [
            dict(id="old", objective="旧实验", method="puct", nodes=[], version=1)
        ]
        self.design.update(status="design", step=2)
        above = str(ui.view(ui.ABOVE, self.state))
        self.assertIn("检查点", above)
        self.assertIn("ed_yes_", above)
        self.assertNotIn("程序演进实验", above)
        self.assertNotIn("ed_yes_", str(ui.view(ui.BAR, self.state)))
        self.design.update(status="unsupported", step=2)
        above = str(ui.view(ui.ABOVE, self.state))
        self.assertNotIn("程序演进实验", above)

    def test_evolve_entry_actions_open_dedicated_panel(self):
        start = ui.notebook_start()
        self.assertEqual(buttons(start)["pick_evolve"].props.get("openPanel"), "evolve")
        self.state["design"]["status"] = "running"
        bar = ui.composer_controls(self.state)
        self.assertEqual(buttons(bar)["ed_board"].props.get("openPanel"), "evolve")
        self.state["design"]["status"] = "design"
        self.assertEqual(
            ui.confirm_experiment(self.state["design"]).props.get("openPanel"),
            "evolve",
        )
        self.state["mode"] = "tree"
        self.state["versions"] = [dict(id=1, stage="evolve")]
        self.state.update(last_reply="reply", reply_version=1)
        reply = ui.reply_main(self.state, "reply")
        self.assertEqual(buttons(reply)["go_evolve"].props.get("openPanel"), "evolve")

    def test_evolve_panel_has_sd_overview_chart_tree_and_budget(self):
        self.design.update(
            step=4, status="done", kind="program", metric="mae",
            direction="minimize", rounds=2, version=1,
            job=dict(
                id="job", method="puct", winner=1, calls=2,
                test=[2.0, 1.0], model="test",
                nodes=[
                    dict(index=0, score=0.4, parent=None, label="baseline.py"),
                    dict(index=1, score=0.8, parent=0, label="candidate.py"),
                ],
            ),
        )
        chart = diagram.evolve_chart_svg(self.design)
        tree = diagram.evolve_tree_svg(self.design)
        self.assertIn("<svg", chart)
        self.assertIn("基线", chart)
        self.assertIn("<svg", tree)
        self.assertIn("候选 #1", tree)
        self.assertEqual(diagram.evolve_chart_svg(dict(kind="program")), "")
        self.assertEqual(diagram.evolve_tree_svg(dict(kind="program")), "")
        root = ui.view(
            ui.PANEL, self.state, standalone=True,
            chart_url="/chart.svg", tree_url="/tree.svg",
        )
        self.assertTrue(validate_root(root).ok)
        text = str(root)
        for label in ("最佳分数", "有效候选", "代数", "算法", "Token",
                      "最佳分数曲线", "搜索树", "预算", "/chart.svg", "/tree.svg"):
            self.assertIn(label, text)
        self.assertIn("0.8", text)
        self.assertIn("2/2", text)

    def test_task_card_shows_history_without_active_design(self):
        self.state.pop("design")
        self.state["experiments"] = [
            dict(id="job", objective="历史压缩实验", method="puct", nodes=[], version=2)
        ]
        state = dict(self.state, mode="off")
        above = ui.view(ui.ABOVE, state)
        text = str(above)
        self.assertIn("历史实验", text)
        self.assertIn("历史压缩实验", text)
        self.assertEqual(buttons(above)["ed_board"].props.get("openPanel"), "evolve")
        self.assertFalse(ui.composer_controls(state).children)


if __name__ == "__main__":
    unittest.main()
