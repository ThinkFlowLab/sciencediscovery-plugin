"""User-removed bundled expert templates stay removed across re-imports."""
import json, tempfile, unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from package.plugins.research import setup_sd


def make_dir(root: Path, names):
    for name in names:
        (root / name).mkdir(parents=True, exist_ok=True)


class FakeRpc:
    def __init__(self, templates):
        self.templates = templates
        self.calls = []

    async def __call__(self, method, params):
        self.calls.append((method, params))
        if method == "agent_templates.list":
            return {"templates": list(self.templates)}
        if method == "agent_templates.import_local":
            return {"id": Path(params["path"]).name}
        if method == "agent_templates.install":
            return {}
        if method == "skills.list":
            return {"skills": []}
        raise AssertionError(method)


def new_results():
    return dict(experts=[], inactive=[], skipped=[], failed=[])


class ExpertRemoval(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "experts"
        self.src.mkdir()
        self.stamp = self.root / "state" / "experts-test.json"
        self.enterContext(patch.object(setup_sd, "EXPERT_STAMP", self.stamp))

    async def test_first_run_records_seen_and_imports_active_templates(self):
        make_dir(self.src, ["sd-code-engineer", "sd-report-writer", "sd-assessment-screener"])
        rpc = FakeRpc([])
        results = new_results()
        ledger = setup_sd.load_expert_ledger()
        await setup_sd.import_experts(rpc, self.src, results, ledger)
        self.assertEqual(results["experts"], ["sd-code-engineer", "sd-report-writer"])
        self.assertEqual(results["inactive"], ["sd-assessment-screener"])
        self.assertEqual(ledger["seen"], {"sd-code-engineer", "sd-report-writer", "sd-assessment-screener"})
        self.assertEqual(ledger["removed"], set())
        imports = [p["path"] for m, p in rpc.calls if m == "agent_templates.import_local"]
        installs = [p["id"] for m, p in rpc.calls if m == "agent_templates.install"]
        self.assertEqual(len(imports), 3)
        self.assertEqual(installs, ["sd-code-engineer", "sd-report-writer"])

    async def test_removed_expert_is_not_reimported_on_next_run(self):
        make_dir(self.src, ["sd-code-engineer", "sd-report-writer"])
        rpc = FakeRpc([])
        ledger = setup_sd.load_expert_ledger()
        await setup_sd.import_experts(rpc, self.src, new_results(), ledger)
        rpc.calls.clear()
        rpc.templates = [dict(id="sd-code-engineer", installed=True)]
        results = new_results()
        await setup_sd.import_experts(rpc, self.src, results, ledger)
        self.assertEqual(results["reusedExperts"], {"sd-code-engineer": "sd-code-engineer"})
        self.assertEqual(results["removedExperts"], ["sd-report-writer"])
        self.assertEqual(ledger["removed"], {"sd-report-writer"})
        self.assertFalse(any(p["path"].endswith("sd-report-writer") for m, p in rpc.calls if m == "agent_templates.import_local"))
        self.assertFalse(any(p["id"] == "sd-report-writer" for m, p in rpc.calls if m == "agent_templates.install"))

    async def test_import_experts_imports_template_added_in_new_version(self):
        make_dir(self.src, ["sd-report-writer", "sd-new-role"])
        ledger = {"seen": {"sd-report-writer"}, "removed": set()}
        rpc = FakeRpc([dict(id="sd-report-writer", installed=True)])
        results = new_results()
        await setup_sd.import_experts(rpc, self.src, results, ledger)
        self.assertEqual(results["reusedExperts"], {"sd-report-writer": "sd-report-writer"})
        self.assertEqual(results["experts"], ["sd-new-role"])
        self.assertEqual(ledger["seen"], {"sd-report-writer", "sd-new-role"})
        self.assertEqual(ledger["removed"], set())
        imports = [Path(p["path"]).name for m, p in rpc.calls if m == "agent_templates.import_local"]
        self.assertEqual(imports, ["sd-new-role"])

    async def test_reappearing_template_clears_removed_and_is_reused(self):
        make_dir(self.src, ["sd-report-writer"])
        ledger = {"seen": {"sd-report-writer"}, "removed": {"sd-report-writer"}}
        rpc = FakeRpc([dict(id="sd-report-writer", installed=False)])
        results = new_results()
        await setup_sd.import_experts(rpc, self.src, results, ledger)
        self.assertEqual(results["reusedExperts"], {"sd-report-writer": "sd-report-writer"})
        self.assertEqual(results["expertDrafts"], ["sd-report-writer"])
        self.assertEqual(results.get("removedExperts", []), [])
        self.assertEqual(ledger["removed"], set())
        self.assertFalse(any(m == "agent_templates.import_local" for m, _ in rpc.calls))

    async def test_expert_status_reports_removed_separately_from_missing(self):
        rows = [dict(id="sd-a", installed=True)]
        ledger = {"seen": {"sd-a", "sd-b"}, "removed": {"sd-b"}}
        status = setup_sd.expert_status(rows, ["sd-a", "sd-b", "sd-c"], ledger)
        self.assertEqual(status, dict(installed=1, pending=[], missing=["sd-c"], removed=["sd-b"]))
        plain = setup_sd.expert_status(rows, ["sd-a", "sd-b", "sd-c"])
        self.assertEqual(plain, dict(installed=1, pending=[], missing=["sd-b", "sd-c"]))

    async def test_load_expert_ledger_tolerates_missing_or_corrupt_file(self):
        self.assertEqual(setup_sd.load_expert_ledger(), {"seen": set(), "removed": set()})
        self.stamp.parent.mkdir(parents=True, exist_ok=True)
        self.stamp.write_text("{not json", encoding="utf-8")
        self.assertEqual(setup_sd.load_expert_ledger(), {"seen": set(), "removed": set()})
        self.stamp.write_text(json.dumps({"seen": ["sd-a", 3, None], "removed": "bad"}), encoding="utf-8")
        self.assertEqual(setup_sd.load_expert_ledger(), {"seen": {"sd-a"}, "removed": set()})
        self.stamp.write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
        self.assertEqual(setup_sd.load_expert_ledger(), {"seen": set(), "removed": set()})

    async def test_save_and_load_expert_ledger_round_trip(self):
        setup_sd.save_expert_ledger({"seen": {"sd-b", "sd-a"}, "removed": {"sd-b"}})
        self.assertEqual(setup_sd.load_expert_ledger(), {"seen": {"sd-a", "sd-b"}, "removed": {"sd-b"}})
        self.assertEqual(json.loads(self.stamp.read_text()), {"seen": ["sd-a", "sd-b"], "removed": ["sd-b"]})

    async def test_resources_panel_says_removed_experts_stay_removed(self):
        from package.plugins.research import extension as ui
        state = ui.unpack(SimpleNamespace(exists=False))
        state["page"] = "tools"
        state["_expert_status"] = dict(installed=1, pending=[], missing=[], removed=["sd-b"])
        detail = str(ui.view(ui.PANEL, state))
        self.assertIn("已安装 1 项，待安装 0 项", detail)
        self.assertIn("按用户设置移除 1 项", detail)
        self.assertIn("不会自动重装", detail)
        self.assertNotIn("未找到 1 份模板", detail)

    async def test_import_resources_passes_ledger_and_persists_removed_expert(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        package = root / "pkg"
        make_dir(package / "resources" / "experts", ["sd-demo-role"])
        make_dir(package / "resources" / "skills", [])
        stamp = root / "state" / "experts.json"
        templates = []

        @asynccontextmanager
        async def gateway():
            rpc = FakeRpc(templates)
            yield rpc

        import_resources = setup_sd.import_resources
        with patch.object(setup_sd, "PACKAGE", package), \
                patch.object(setup_sd, "EXPERT_STAMP", stamp), \
                patch.object(setup_sd, "local_gateway", gateway), \
                patch.object(setup_sd, "import_skills", AsyncMock()), \
                patch.object(setup_sd, "host_sources", AsyncMock(return_value={"used": {}, "unavailable": []})), \
                patch.object(setup_sd, "connect_service", AsyncMock(return_value="disabled")):
            first = await import_resources()
            self.assertEqual(first["experts"], ["sd-demo-role"])
            self.assertEqual(first["removedExperts"], [])
            self.assertEqual(json.loads(stamp.read_text()), {"seen": ["sd-demo-role"], "removed": []})
            second = await import_resources()
            self.assertEqual(second["experts"], [])
            self.assertEqual(second["removedExperts"], ["sd-demo-role"])
            self.assertEqual(json.loads(stamp.read_text()), {"seen": ["sd-demo-role"], "removed": ["sd-demo-role"]})


if __name__ == "__main__":
    unittest.main()
