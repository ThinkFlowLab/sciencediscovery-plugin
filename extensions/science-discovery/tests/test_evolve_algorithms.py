"""Evolve algorithm plugin: unified registry, task selection, explicit failures."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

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


if __name__ == "__main__":
    unittest.main()
