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
        for name in ("gridprobe", "tmpalg", "bad", "no_such_alg"):
            algorithms.unregister(name)

    async def asyncTearDown(self):
        for name in ("gridprobe", "tmpalg"):
            algorithms.unregister(name)

    def test_builtin_algorithms_and_era_alias_are_registered(self):
        from package.plugins.research.sciencediscovery_evolve.openevolve_engine import (
            OpenEvolveEngine,
        )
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

    async def test_registered_module_algorithm_is_selected_by_task(self):
        spec = algorithms.Algorithm(
            name="gridprobe", label="GridProbe", method="gridprobe",
            loader=lambda: FakeEngine, quiet_tokens=8_000, extended_tokens=64_000,
            description="test algorithm",
        )
        algorithms.register(spec)
        self.assertIn("gridprobe", algorithms.names())
        self.assertIs(engines.load("gridprobe"), FakeEngine)
        state = dict(active=0, branches=[dict(name="Q", notes=[])])
        d = experiment.create(state, "优化网格参数", {"algorithm": "gridprobe"})
        self.assertEqual(d["algorithm"], "gridprobe")
        self.assertEqual(experiment.algorithm(d), "GridProbe")
        self.assertEqual(programs.budget(dict(kind="program", algorithm="gridprobe",
                                              extended=True))["maxTokensPerCall"], 64_000)
        self.assertEqual(programs.budget(dict(kind="program", algorithm="gridprobe"))["maxTokensPerCall"], 8_000)
        self.assertEqual(experiment.program_options("用 GridProbe 跑 3 次，workers=1", {})["algorithm"],
                         "gridprobe")
        self.assertTrue(experiment.design_edit("改用 gridprobe", "program"))
        call = NS(tool_name="create_evolve_run", arguments=json.dumps(
            dict(algorithm="gridprobe", statement="x")))
        self.assertEqual(agent_tools._event_arguments(call, "create_evolve_run")["algorithm"],
                         "gridprobe")
        fresh = dict(active=0, mode="evolve", page="evolve", branches=[dict(name="Q", notes=[])])
        self.assertTrue(extension.update(fresh, "ed_algorithm", "gridprobe"))
        self.assertEqual(fresh["algorithm"], "gridprobe")
        self.assertFalse(extension.update(fresh, "ed_algorithm", "no_such_alg"))
        status = await runtime_server.engine_status("gridprobe")
        self.assertTrue(status["ready"])
        self.assertEqual(status["algorithm"], "gridprobe")

    def test_separate_module_self_registers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom_grid.py"
            path.write_text(
                "from package.plugins.research.evolve_algorithms import Algorithm, register\n"
                "class Engine:\n"
                "    def __init__(self, store_root=None, completion_factory=None): pass\n"
                "    def run(self, spec, emit, should_stop): pass\n"
                "register(Algorithm(name='tmpalg', label='TmpAlg', method='tmpalg',\n"
                "                   loader=lambda: Engine))\n",
                encoding="utf-8",
            )
            self.assertIn("tmpalg", algorithms.discover(tmp))
        self.assertIs(engines.load("tmpalg").__name__, "Engine")
        state = dict(active=0, branches=[dict(name="Q", notes=[])])
        self.assertEqual(experiment.create(state, "目标", {"algorithm": "tmpalg"})["algorithm"],
                         "tmpalg")

    def test_registration_rejects_invalid_or_duplicate_names(self):
        for name in ("", "Bad Name", "UPPER", "a" * 40):
            with self.subTest(name=name), self.assertRaises(ValueError):
                algorithms.register(algorithms.Algorithm(
                    name=name, label="x", method=name, loader=lambda: FakeEngine))
        with self.assertRaises(ValueError):
            algorithms.register(algorithms.Algorithm(
                name="puct", label="again", method="puct", loader=lambda: FakeEngine))
        with self.assertRaises(ValueError):
            algorithms.register(algorithms.Algorithm(
                name="gridprobe", label="x", method="gridprobe", loader=lambda: FakeEngine,
                aliases=("era",)))
        spec = algorithms.Algorithm(
            name="gridprobe", label="x", method="gridprobe", loader=lambda: FakeEngine)
        algorithms.register(spec)
        with self.assertRaises(ValueError):
            algorithms.register(algorithms.Algorithm(
                name="gridprobe2", label="x", method="gridprobe2", loader=lambda: FakeEngine,
                aliases=("gridprobe",)))

    async def test_unknown_algorithm_fails_explicitly_without_starting(self):
        with self.assertRaises(engines.UnsupportedAlgorithm) as raised:
            engines.load("no_such_alg")
        self.assertIn("未知算法 no_such_alg", str(raised.exception))
        self.assertIn("puct", str(raised.exception))
        self.assertIn("openevolve", str(raised.exception))
        status = await runtime_server.engine_status("no_such_alg")
        self.assertFalse(status["ready"])
        self.assertIn("未知算法 no_such_alg", status["error"])

        # Chat command: unknown --algorithm becomes an explicit design error.
        state = dict(mode="off", active=0, branches=[dict(name="Q", notes=[])])
        handled = await experiment.message(
            state, "/evolve-design --algorithm no_such_alg 优化浮点求和", [], None)
        self.assertTrue(handled)
        self.assertIn("未知算法 no_such_alg", state["design"]["error"])
        self.assertEqual(state["design"]["status"], "unsupported")

        # Design edit: unknown algorithm keeps the previous one and reports.
        state = dict(mode="evolve", active=0, branches=[dict(name="Q", notes=[])])
        d = experiment.create(state, "优化压缩", {"algorithm": "puct"})
        d.update(step=2, status="design", kind="program")
        await experiment.message(state, "改用 no_such_alg", [], None)
        self.assertEqual(d["algorithm"], "puct")
        self.assertIn("未知算法 no_such_alg", d["error"])

        # Agent tool: refused before creating a design.
        snap = NS(exists=True, value=state, version=1)

        async def save(key, value, expected_version):
            snap.value = value
            snap.version += 1

        ops = NS(
            session_context=NS(session_id="alg", metadata={}),
            state=NS(get=AsyncMock(return_value=snap), set=save),
            tool=NS(register=AsyncMock()),
            session=NS(model=AsyncMock(return_value=dict(selection=dict(type="model", id="m")))),
        )
        host = extension.Research()
        host.inflight[host.sid(ops)] = dict(user_query="创建实验", request_id="req")
        snap.value = dict(mode="off", active=0, branches=[dict(name="Q", notes=[])])
        answer = await agent_tools.invoke(
            host, ops, "create_evolve_run",
            dict(algorithm="no_such_alg", statement="优化目标", designProgram=True, expansions=1),
        )
        self.assertIn("未知算法 no_such_alg", answer["error"])
        self.assertNotIn("design", snap.value)

    def test_builtin_command_budget_and_labels_are_unchanged(self):
        self.assertEqual(
            experiment.command("/evolve-design --algorithm openevolve --no-confirm 优化压缩", []),
            ("优化压缩", {"algorithm": "openevolve", "auto": True}))
        self.assertEqual(
            experiment.command("/evolve-design --algorithm puct 优化压缩", []),
            ("优化压缩", {"algorithm": "puct"}))
        self.assertEqual(
            experiment.program_options("PUCT expansions=24, workers=3", {}),
            dict(algorithm="puct", rounds=24, workers=3))
        self.assertEqual(experiment.algorithm(dict(algorithm="puct")), "PUCT")
        self.assertEqual(experiment.algorithm(dict(algorithm="openevolve")), "OpenEvolve")
        self.assertEqual(programs.EXTENDED, {"puct": 96_000, "openevolve": 128_000})
        self.assertEqual(programs.budget(dict(kind="program", algorithm="puct", extended=True))["maxTokensPerCall"], 96_000)
        self.assertEqual(programs.budget(dict(kind="program", algorithm="openevolve", extended=True))["maxTokensPerCall"], 128_000)


if __name__ == "__main__":
    unittest.main()
