"""Evolve algorithm plugin: unified registry, task selection, explicit failures."""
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
    engines,
    evolve_algorithms as algorithms,
    experiment,
    extension,
    programs,
    runtime_server,
)


class FakeEngine:
    def __init__(self, store_root=None, completion_factory=None):
        self.store_root = store_root
        self.completion_factory = completion_factory

    def run(self, spec, emit, should_stop):
        emit(dict(type="search_finished", status="succeeded", bestNodeIndex=0))


class AlgorithmRegistry(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        algorithms.ensure_loaded()
        for name in ("gridprobe", "tmpalg", "no_such_alg"):
            algorithms.unregister(name)

    async def asyncTearDown(self):
        for name in ("gridprobe", "tmpalg"):
            algorithms.unregister(name)

    # ---- c1: registry core ----
    def test_builtin_algorithms_and_era_alias_are_registered(self):
        from package.plugins.research.sciencediscovery_evolve.openevolve_engine import OpenEvolveEngine
        from package.plugins.research.sciencediscovery_evolve.puct_engine import PuctEngine

        self.assertEqual(algorithms.names(), ["puct", "openevolve"])
        self.assertIs(algorithms.load("puct"), PuctEngine)
        self.assertIs(algorithms.load("openevolve"), OpenEvolveEngine)
        self.assertEqual(algorithms.canonical("era"), "puct")
        self.assertIs(algorithms.load("era"), PuctEngine)
        self.assertEqual(algorithms.label("puct"), "PUCT")
        self.assertEqual(algorithms.label("openevolve"), "OpenEvolve")
        self.assertEqual(algorithms.method("puct"), "puct")
        self.assertEqual(algorithms.method("openevolve"), "open")
        self.assertEqual(algorithms.tokens("puct", extended=True), 96_000)
        self.assertEqual(algorithms.tokens("openevolve", extended=True), 128_000)
        self.assertEqual(algorithms.tokens("puct", extended=False), 16_000)
        self.assertEqual(programs.EXTENDED["puct"], 96_000)
        self.assertEqual(programs.EXTENDED["openevolve"], 128_000)
        self.assertEqual(programs.budget(dict(kind="program", algorithm="openevolve", extended=True))["maxTokensPerCall"], 128_000)
        self.assertEqual(programs.budget(dict(kind="program", algorithm="puct"))["maxTokensPerCall"], 16_000)

    def test_separate_module_self_registers_without_editing_core(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom_grid.py"
            path.write_text(
                "from package.plugins.research.evolve_algorithms import Algorithm, register\n"
                "class Engine:\n"
                "    def __init__(self, store_root=None, completion_factory=None): pass\n"
                "    def run(self, spec, emit, should_stop): pass\n"
                "register(Algorithm(name='tmpalg', label='TmpAlg', method='tmpalg',\n"
                "                   loader=lambda: Engine, description='独立模块算法'))\n",
                encoding="utf-8",
            )
            self.assertIn("tmpalg", algorithms.discover(tmp))
        self.assertIs(engines.load("tmpalg").__name__, "Engine")
        state = dict(active=0, branches=[dict(name="Q", notes=[])])
        self.assertEqual(experiment.create(state, "目标", {"algorithm": "tmpalg"})["algorithm"], "tmpalg")

    def test_registration_rejects_invalid_duplicate_and_conflicting_aliases(self):
        for name in ("", "Bad Name", "UPPER", "a" * 40):
            with self.subTest(name=name), self.assertRaises(ValueError):
                algorithms.register(algorithms.Algorithm(
                    name=name, label="x", method=name, loader=lambda: FakeEngine))
        with self.assertRaises(ValueError):
            algorithms.register(algorithms.Algorithm(
                name="puct", label="again", method="puct", loader=lambda: FakeEngine))
        algorithms.register(algorithms.Algorithm(
            name="gridprobe", label="GridProbe", method="gridprobe", loader=lambda: FakeEngine))
        with self.assertRaises(ValueError):
            algorithms.register(algorithms.Algorithm(
                name="tmpalg", label="x", method="tmpalg", loader=lambda: FakeEngine,
                aliases=("era",)))


    # ---- c2: task selection and explicit rejection ----
    async def test_registered_module_algorithm_is_selected_by_task(self):
        algorithms.register(algorithms.Algorithm(
            name="gridprobe", label="GridProbe", method="gridprobe",
            loader=lambda: FakeEngine, quiet_tokens=8_000, extended_tokens=64_000,
            description="test algorithm"))
        self.assertIn("gridprobe", algorithms.names())
        self.assertIs(engines.load("gridprobe"), FakeEngine)
        state = dict(active=0, branches=[dict(name="Q", notes=[])])
        d = experiment.create(state, "优化网格参数", {"algorithm": "gridprobe"})
        self.assertEqual(d["algorithm"], "gridprobe")
        self.assertEqual(experiment.algorithm(d), "GridProbe")
        self.assertEqual(programs.budget(dict(kind="program", algorithm="gridprobe",
                                              extended=True))["maxTokensPerCall"], 64_000)
        self.assertEqual(programs.budget(dict(kind="program", algorithm="gridprobe"))["maxTokensPerCall"], 8_000)
        self.assertEqual(experiment.program_options("用 GridProbe 跑 3 次，workers=1", {})["algorithm"], "gridprobe")
        self.assertTrue(experiment.design_edit("改用 gridprobe", "program"))
        call = NS(tool_name="create_evolve_run", arguments=json.dumps(
            dict(algorithm="gridprobe", statement="x")))
        self.assertEqual(agent_tools._event_arguments(call, "create_evolve_run")["algorithm"], "gridprobe")
        fresh = dict(active=0, mode="evolve", page="evolve", branches=[dict(name="Q", notes=[])])
        self.assertTrue(extension.update(fresh, "ed_algorithm", "gridprobe"))
        self.assertEqual(fresh["algorithm"], "gridprobe")
        status = await runtime_server.engine_status("gridprobe")
        self.assertTrue(status["ready"])
        self.assertEqual(status["algorithm"], "gridprobe")

    async def test_command_and_tool_accept_registered_or_era_algorithm(self):
        body, flags = experiment.command("/evolve-design --algorithm era 优化排序", [])
        self.assertEqual(flags["algorithm"], "puct")
        self.assertNotIn("algorithmError", flags)
        self.assertEqual(body, "优化排序")
        d = experiment.create(dict(active=0, branches=[dict(name="Q", notes=[])]),
                              "优化排序", dict(algorithm="era"))
        self.assertEqual(d["algorithm"], "puct")

    async def test_unknown_algorithm_is_refused_everywhere_without_creating_run(self):
        state = dict(active=0, branches=[dict(name="Q", notes=[])])
        body, flags = experiment.command("/evolve-design --algorithm nope 优化排序", [])
        self.assertIn("未知算法 nope", flags.get("algorithmError", ""))
        self.assertIn("puct", flags["algorithmError"])
        d = experiment.create(state, "优化排序", flags)
        self.assertEqual(d["status"], "unsupported")
        self.assertIn("未知算法 nope", d["error"])
        self.assertFalse(d["auto"])
        with self.assertRaises(algorithms.UnsupportedAlgorithm):
            engines.load("nope")
        args = dict(algorithm="nope", statement="优化排序")
        host = extension.Research()
        snap = NS(exists=False, version=0)
        async def save(ref, value, expected_version):
            snap.value = value; snap.exists = True; snap.version += 1
        ops = NS(session_context=NS(session_id="test", metadata={}),
                 state=NS(get=AsyncMock(return_value=snap), set=save),
                 tool=NS(register=AsyncMock()))
        host.inflight[host.sid(ops)] = dict(user_query="创建一个本地实验", request_id="req")
        result = await agent_tools.invoke(host, ops, "create_evolve_run", args)
        self.assertIn("未知算法 nope", result.get("error", ""))
        self.assertEqual(state["design"]["status"], "unsupported")
        self.assertNotIn("launch", state.get("design", {}))
        status = await runtime_server.engine_status("nope")
        self.assertFalse(status["ready"])
        self.assertIn("未知算法 nope", status["error"])
        self.assertIsNone(algorithms.canonical("nope"))

    async def test_unknown_registered_algorithm_edit_keeps_existing_choice(self):
        state = dict(active=0, mode="evolve", page="evolve", branches=[dict(name="Q", notes=[])])
        design = experiment.create(state, "")
        self.assertEqual(design["algorithm"], "puct")
        self.assertFalse(extension.update(state, "ed_algorithm", "nope"))
        self.assertEqual(state.get("algorithm"), None)
        self.assertEqual(design["algorithm"], "puct")
        self.assertTrue(extension.update(state, "ed_algorithm", "era"))
        self.assertEqual(state["algorithm"], "puct")
        self.assertEqual(design["algorithm"], "puct")
        design.update(step=1, status="design", kind="program", objective="优化排序")
        self.assertTrue(await experiment.message(state, "改用 nope", [], None))
        self.assertIn("未知算法 nope", design["error"])
        self.assertEqual(design["algorithm"], "puct")

    def test_default_algorithms_keep_previous_behaviour(self):
        state = dict(active=0, branches=[dict(name="Q", notes=[])])
        d = experiment.create(state, "优化排序")
        self.assertEqual(d["algorithm"], "puct")
        self.assertEqual(experiment.algorithm(d), "PUCT")
        self.assertEqual(experiment.preferred_algorithm(state), "puct")
        d["algorithm"] = "openevolve"
        self.assertEqual(experiment.algorithm(d), "OpenEvolve")
        self.assertEqual(experiment.method_label("open"), "OpenEvolve")
        self.assertEqual(experiment.method_label("puct"), "PUCT")



    # ---- c3: panel registry information and parameter hints ----
    def test_panel_lists_registered_algorithms_with_limits_and_command_hint(self):
        state = dict(mode="evolve", page="evolve", active=0, branches=[dict(name="Q", notes=[])])
        panel = str(extension.view(extension.PANEL, state))
        for expected in ("已注册算法", "PUCT", "OpenEvolve", "PUCT 树搜索", "OpenEvolve 岛屿归档搜索",
                         "16,000", "96,000", "128,000", "/evolve-design --algorithm"):
            self.assertIn(expected, panel)

    def test_panel_registry_information_follows_newly_registered_algorithm(self):
        algorithms.register(algorithms.Algorithm(
            name="gridprobe", label="GridProbe", method="gridprobe",
            loader=lambda: FakeEngine, quiet_tokens=8_000, extended_tokens=64_000,
            description="网格探针搜索"))
        state = dict(mode="evolve", page="evolve", active=0, branches=[dict(name="Q", notes=[])])
        panel = str(extension.view(extension.PANEL, state))
        self.assertIn("GridProbe", panel)
        self.assertIn("网格探针搜索", panel)
        self.assertIn("64,000", panel)
        self.assertNotIn("nope", str(algorithms.choices()))

    def test_registry_infos_include_builtin_defaults_and_aliases(self):
        infos = {item["name"]: item for item in algorithms.infos()}
        self.assertEqual(set(infos) >= {"puct", "openevolve"}, True)
        self.assertEqual(infos["puct"]["quietTokens"], 16_000)
        self.assertEqual(infos["puct"]["extendedTokens"], 96_000)
        self.assertEqual(infos["puct"]["aliases"], ["era"])
        self.assertEqual(infos["openevolve"]["extendedTokens"], 128_000)
        self.assertTrue(infos["openevolve"]["description"])



if __name__ == "__main__":
    unittest.main()
