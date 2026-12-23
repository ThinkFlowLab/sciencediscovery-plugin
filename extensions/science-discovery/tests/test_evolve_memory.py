"""Evolve memory plugin: per-task isolation, bounded summaries, error isolation, clear/disable."""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import (
    codec,
    evolve_memory as mem,
    experiment,
    memory as science_memory,
    setup_sd,
)


def make_job(change="改进了排序", score=0.83, winner=2):
    return dict(
        algorithm="puct", kind="program", winner=winner,
        nodes=[
            dict(index=0, score=0.5),
            dict(index=1, score=0.7),
            dict(index=winner, score=score, changeSummary=change),
        ],
    )


class MemoryCases(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = setup_sd.STATE_DIR
        setup_sd.STATE_DIR = Path(self.tmp.name)
        self.addCleanup(lambda: setattr(setup_sd, "STATE_DIR", self.old))
        self.state = dict(mode="off", active=0, branches=[dict(name="Q", notes=[])])

    def design(self, task=None, enabled=True):
        flags = {"algorithm": "puct"}
        if enabled:
            flags["memory"] = True
        if task is not None:
            flags["memoryTask"] = task
        s = dict(mode="evolve", active=0, page="evolve",
                 branches=[dict(name="Q", notes=[])])
        return s, experiment.create(s, "优化排序算法", flags)

    def test_disabled_by_default_never_reads_or_writes(self):
        s, d = self.design(enabled=False)
        self.assertFalse(mem.enabled(d))
        self.assertEqual(mem.load_summary(d), "")
        self.assertFalse(mem.on_run_finished(d, job=make_job()))
        self.assertFalse((Path(self.tmp.name) / "evolve-memory").exists())
        self.assertEqual(mem.status(d)["entries"], 0)

    def test_same_task_reuses_summary_and_tasks_are_isolated(self):
        s, first = self.design(task="theme-A")
        self.assertTrue(mem.enabled(first))
        self.assertTrue(mem.on_run_finished(first, job=make_job("第一次改进", 0.81, 1)))
        self.assertTrue(mem.on_run_finished(first, job=make_job("第二次改进", 0.91, 2)))
        s2, second = self.design(task="theme-A")
        summary = mem.load_summary(second)
        self.assertIn("第二次改进", summary)
        self.assertIn("第一次改进", summary)
        self.assertLess(summary.index("第二次改进"), summary.index("第一次改进"))
        self.assertIn("puct", summary)
        _s3, other = self.design(task="theme-B")
        self.assertEqual(mem.load_summary(other), "")
        _s4, other_objective = self.design(task=None)
        other_objective["objective"] = "完全不同的任务"
        self.assertEqual(mem.load_summary(other_objective), "")
        _s5, disabled = self.design(task=None, enabled=False)
        disabled["memory"] = dict(enabled=False, taskId="theme-A")
        self.assertEqual(mem.load_summary(disabled), "")
        self.assertFalse(mem.on_run_finished(disabled, job=make_job("不应写入")))
        self.assertNotIn("不应写入", mem.load_summary(second))

    def test_summary_length_is_bounded_for_long_multibyte_entries(self):
        s, d = self.design(task="cap-task")
        long_change = "很长的中文改进说明" * 400
        for n in range(12):
            mem.on_run_finished(d, job=make_job(long_change + str(n), 0.5 + n / 100, n + 1))
        summary = mem.load_summary(d)
        self.assertLessEqual(len(summary), mem.MAX_SUMMARY_CHARS)
        self.assertTrue(summary)
        for line in summary.splitlines():
            self.assertLessEqual(len(line), mem.MAX_ENTRY_CHARS)
        block = mem.prompt_block(summary)
        self.assertLessEqual(len(block), mem.MAX_PROMPT_CHARS)
        # The JSON file also caps entries to the newest MAX_ENTRIES.
        entries = mem.load_entries(d)
        self.assertEqual(len(entries), mem.MAX_ENTRIES)
        self.assertLessEqual(len(entries[-1]["change"]), mem.MAX_ENTRY_CHARS)
        # A tiny limit still returns a bounded string.
        self.assertLessEqual(len(mem.load_summary(d, limit=10)), 10)

    async def test_memory_errors_never_break_search(self):
        s, d = self.design(task="broken")
        with patch.object(mem, "_write_entries", side_effect=OSError("disk full")):
            self.assertFalse(mem.on_run_finished(d, job=make_job()))
        with patch.object(mem, "_read_entries", side_effect=ValueError("corrupt")):
            self.assertEqual(mem.load_summary(d), "")
            self.assertEqual(mem.status(d)["chars"], 0)
        path = mem.path_for("broken")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(mem.load_summary(d), "")
        self.assertFalse(mem.on_run_finished(d, job=make_job()))
        # A real codec search still completes with the broken store.
        sample = Path(codec.__file__).read_bytes()
        corpus = codec.corpus(sample)
        state = dict(mode="evolve", active=0, branches=[dict(name="Q", notes=[])])
        plan = experiment.create(state, "优化压缩", {"algorithm": "puct", "memory": True, "memoryTask": "broken"})
        plan.update(local=True, rounds=2, base=list(codec.BASE), input="codec.txt",
                    probe=codec.probe(corpus, list(codec.BASE)))
        async def notify(n):
            pass
        job = await experiment.execute(plan, corpus, notify, threading.Event())
        self.assertIn("winner", job)

    def test_separate_from_science_memory_and_clear(self):
        s, d = self.design(task="sep-task")
        mem.on_run_finished(d, job=make_job("只属于演化任务记忆", 0.77, 1))
        self.assertTrue(mem.load_summary(d))
        snapshot = science_memory.snapshot(dict(
            branches=[dict(name="Q", notes=[])],
            design=d,
        ))
        graph = science_memory.project(dict(
            branches=[dict(name="Q", notes=[])],
            design=d,
        ))
        self.assertNotIn("只属于演化任务记忆", json.dumps(snapshot, ensure_ascii=False))
        self.assertNotIn("只属于演化任务记忆", json.dumps(graph, ensure_ascii=False))
        self.assertIn("evolve-memory", str(mem.store_dir()))
        self.assertNotIn("sciencediscovery_memory_graph", str(mem.store_dir()))
        cleared = mem.clear(d)
        self.assertTrue(cleared["cleared"])
        self.assertEqual(mem.load_summary(d), "")
        self.assertEqual(mem.status(d)["entries"], 0)
        self.assertFalse(mem.clear(d)["cleared"])
        # Clearing through a task id works and does not touch another task.
        s2, other = self.design(task="other-task")
        mem.on_run_finished(other, job=make_job("另一个任务"))
        mem.on_run_finished(d, job=make_job("恢复后"))
        self.assertTrue(mem.clear("sep-task")["cleared"])
        self.assertEqual(mem.load_summary(d), "")
        self.assertIn("另一个任务", mem.load_summary(other))

    async def test_program_prompt_injects_only_bounded_task_memory(self):
        s, d = self.design(task="prompt-task")
        d["kind"] = "program"
        d.update(metric="score", direction="maximize", bounds=[0, 1],
                 rounds=1, input="draft", hashes=["x"], files=["baseline.py", "evaluate.py"],
                 draft=dict(contract="c", baseline="def f(): return 1",
                            evaluator="import candidate", metric="score", direction="maximize", bounds=[0, 1]))
        mem.on_run_finished(d, job=make_job("历史改进线索" * 30, 0.9, 1))
        captured = {}

        class FakeEngine:
            def __init__(self, store_root=None, completion_factory=None):
                self.completion_factory = completion_factory

            def run(self, spec, emit, gate):
                mutate = self.completion_factory(spec, None, gate)
                captured["reply"] = mutate("p")

        def generate(prompt, instruction):
            captured["instruction"] = instruction
            return "```python\ndef f(): return 2\n```"

        with patch.object(experiment.programs.engines if hasattr(experiment.programs, "engines") else __import__("package.plugins.research.engines", fromlist=["load"]), "load", return_value=FakeEngine):
            pass
        from package.plugins.research import engines
        with patch.object(engines, "load", return_value=FakeEngine):
            with self.assertRaises(Exception):
                experiment.programs.run(d, ["def f(): return 1", "import candidate"], generate,
                                        lambda n: None, threading.Event())
        instruction = captured.get("instruction", "")
        self.assertIn("跨运行任务记忆", instruction)
        self.assertIn("历史改进线索", instruction)
        self.assertLessEqual(len(instruction), len(instruction.split("跨运行任务记忆", 1)[0]) + mem.MAX_PROMPT_CHARS + 400)
        # A design for another task gets no memory block.
        _s2, other = self.design(task="other-prompt")
        other["kind"] = "program"
        other.update(metric="score", direction="maximize", bounds=[0, 1], rounds=1,
                     input="draft", hashes=["x"], files=["baseline.py", "evaluate.py"],
                     draft=d["draft"])
        captured.clear()
        with patch.object(engines, "load", return_value=FakeEngine):
            with self.assertRaises(Exception):
                experiment.programs.run(other, ["def f(): return 1", "import candidate"], generate,
                                        lambda n: None, threading.Event())
        self.assertNotIn("历史改进线索", captured.get("instruction", ""))

    async def test_save_records_summary_after_codec_run(self):
        state = dict(mode="evolve", active=0, page="evolve", branches=[dict(name="Q", notes=[])])
        plan = experiment.create(state, "优化压缩", {"algorithm": "puct", "memory": True, "memoryTask": "save-task"})
        sample = Path(codec.__file__).read_bytes()
        corpus = codec.corpus(sample)
        plan.update(local=True, rounds=2, base=list(codec.BASE), input="codec.txt",
                    probe=codec.probe(corpus, list(codec.BASE)))
        async def notify(n):
            pass
        job = await experiment.execute(plan, corpus, notify, threading.Event())
        self.assertEqual(mem.load_summary(plan), "")
        experiment.save(state, plan, job)
        summary = mem.load_summary(plan)
        self.assertIn("codec", summary)
        self.assertEqual(mem.status(plan)["entries"], 1)
        self.assertNotIn("def compress", summary)

    async def test_command_flags_enable_memory_per_task(self):
        parsed = experiment.command(
            "/evolve-design --memory-task theme-A --algorithm puct --memory 优化压缩", [])
        self.assertEqual(parsed[0], "优化压缩")
        self.assertTrue(parsed[1]["memory"])
        self.assertEqual(parsed[1]["memoryTask"], "theme-A")
        self.assertEqual(parsed[1]["algorithm"], "puct")
        state = dict(mode="off", active=0, branches=[dict(name="Q", notes=[])])
        await experiment.message(state, "/evolve-design --memory --memory-task theme-A 优化压缩", [], None)
        d = state["design"]
        self.assertTrue(d["memory"]["enabled"])
        self.assertEqual(d["memory"]["taskId"], "theme-A")
        self.assertEqual(mem.status(d)["taskId"], "theme-A")
        # Retrying a failed design keeps its memory configuration.
        state2 = dict(mode="evolve", active=0, branches=[dict(name="Q", notes=[])])
        d2 = experiment.create(state2, "优化压缩", {"memory": True, "memoryTask": "keep-me"})
        d2.update(status="failed", step=4, error="失败")
        await experiment.message(state2, "重试", [], None)
        self.assertEqual(state2["design"]["memory"], d2["memory"] if state2["design"] is d2 else {"enabled": True, "taskId": "keep-me"})


if __name__ == "__main__":
    unittest.main()
