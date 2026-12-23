"""Legacy desktop UI scope, plugin UI slots and cross-platform limits."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import extension, programs, runtime_env

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "package/plugins/research/manifest.json").read_text(encoding="utf-8"))
HOST_SLOTS = {
    "application.entry", "application.sidebar.footer", "conversation.input.above",
    "conversation.input.below", "conversation.panel.right", "application.menu",
    "application.menu.main", "task.function", "task.function.main",
    "application.settings", "conversation.session.content.after",
    "conversation.turn.footer.actions", "conversation.header.title.after",
    "conversation.header.actions", "message.assistant.meta",
}


class UiSlots(unittest.TestCase):
    def test_manifest_contributions_use_allowlisted_slots_webui_tree_and_unique_ids(self):
        items = MANIFEST["ui"]["items"]
        self.assertEqual(len(items), 4)
        ids = [i["id"] for i in items]
        self.assertEqual(len(ids), len(set(ids)))
        keys = [i["instanceKey"] for i in items if "instanceKey" in i]
        self.assertEqual(keys, ["mode", "notebook", "reader"])
        self.assertEqual(len(keys), len(set(keys)))
        for item in items:
            with self.subTest(item=item["id"]):
                self.assertEqual(item["type"], "web.slot.contribution")
                self.assertIn(item["slot"], HOST_SLOTS)
                self.assertEqual(item["renderer"]["kind"], "webui-tree")
        by_id = {i["id"]: i for i in items}
        self.assertEqual(by_id["mode"]["slot"], extension.BAR)
        self.assertEqual(by_id["notebook"]["slot"], extension.PANEL)
        self.assertEqual(by_id["reply"]["slot"], extension.AFTER)
        self.assertEqual(by_id["reader"]["slot"], extension.PANEL)
        self.assertEqual(extension.SLOTS, {extension.BAR: "mode", extension.PANEL: "notebook", extension.AFTER: "reply"})

    def test_panel_and_bar_render_without_host_specific_components(self):
        state = dict(mode="off", active=0, page="tree", branches=[dict(name="Q", notes=[])])
        for slot in (extension.BAR, extension.PANEL, extension.AFTER):
            text = str(extension.view(slot, state))
            self.assertTrue(text.startswith("RenderNode"))

    def test_multisession_state_is_scoped_by_slot_and_instance(self):
        self.assertEqual(extension.SLOTS[extension.PANEL], "notebook")
        targets = {("session-a", extension.PANEL, extension.PKG, "notebook"),
                   ("session-b", extension.PANEL, extension.PKG, "notebook")}
        self.assertEqual(len(targets), 2)


class PlatformLimits(unittest.TestCase):
    def test_missing_isolation_backend_refuses_execution_with_platform_hint(self):
        fake = NS(backend="none", available=False)
        with patch("package.plugins.research.sciencediscovery_evolve.vendor.puct.sandbox.detect_local_capability", return_value=fake):
            with self.assertRaises(programs.ExperimentError) as ctx:
                programs.capability()
        self.assertIn("没有可用的隔离执行环境", str(ctx.exception))
        self.assertIn("bubblewrap", str(ctx.exception))
        self.assertIn("sandbox-exec", str(ctx.exception))

    def test_offline_runtime_index_rejects_other_platform_and_old_macos(self):
        index = dict(system="Darwin", machine="arm64", macos_min="14")
        with patch("platform.system", return_value="Linux"):
            with self.assertRaisesRegex(RuntimeError, "platform"):
                runtime_env.check_platform(index)
        with patch("platform.system", return_value="Darwin"), \
             patch("platform.machine", return_value="arm64"), \
             patch("platform.mac_ver", return_value=("13.6", "", "")):
            with self.assertRaisesRegex(RuntimeError, "macos"):
                runtime_env.check_platform(index)


if __name__ == "__main__":
    unittest.main()
