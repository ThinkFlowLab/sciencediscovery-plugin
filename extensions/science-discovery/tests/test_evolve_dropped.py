"""Dropped expansion notice for Evolve (I6 / E2E-EVOLVE-02)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import experiment, extension as ui


class DroppedExpansions(unittest.TestCase):
    def test_search_summary_carries_dropped_expansions_and_reasons(self):
        job = dict(
            id="j1", stop="max_iters", stopReason="max_iters", attempts=5,
            droppedExpansions=2, droppedReasons=["HTTP 502", "HTTP 503"],
        )
        summary = experiment.search_summary(job)
        self.assertEqual(summary["droppedExpansions"], 2)
        self.assertEqual(summary["droppedReasons"], ["HTTP 502", "HTTP 503"])
        clean = experiment.search_summary(dict(id="j2", attempts=1))
        self.assertNotIn("droppedExpansions", clean)
        self.assertNotIn("droppedReasons", clean)

    def test_experiment_summary_surfaces_dropped_fields(self):
        d = dict(
            id="d1", ix=0, kind="program", status="failed", step=4, objective="优化",
            algorithm="puct", rounds=4, local=False, progress=[], error="失败",
            job=dict(id="j1", nodes=[dict(index=0, score=0.5)], winner=0,
                     droppedExpansions=2, droppedReasons=["HTTP 502"]),
        )
        out = experiment.summary(d)
        self.assertEqual(out["droppedExpansions"], 2)
        self.assertEqual(out["droppedReasons"], ["HTTP 502"])

    def test_panel_shows_dropped_count_and_reason_without_claiming_score(self):
        state = dict(mode="evolve", page="evolve", active=0,
                     branches=[dict(name="Q", notes=[])])
        d = experiment.create(state, "优化排序", {"algorithm": "puct"})
        d.update(
            kind="program", status="failed", step=4, objective="优化排序",
            metric="score", direction="maximize", bounds=[0, 1], rounds=4,
            error="未生成可用结果", job=dict(
                id="j1", method="puct", winner=0, calls=2, model="m",
                nodes=[dict(index=0, score=0.5, text="x", parent=None)],
                droppedExpansions=2,
                droppedReasons=["提供商 HTTP 502", "提供商 HTTP 503"],
            ),
        )
        state["design"] = d
        panel = str(ui.view(ui.PANEL, state))
        self.assertIn("丢失 2 次扩展", panel)
        self.assertIn("提供商 HTTP 502", panel)

    def test_no_dropped_notice_when_nothing_lost(self):
        state = dict(mode="evolve", page="evolve", active=0,
                     branches=[dict(name="Q", notes=[])])
        d = experiment.create(state, "优化排序", {"algorithm": "puct"})
        d.update(
            kind="program", status="failed", step=4, objective="优化排序",
            metric="score", direction="maximize", bounds=[0, 1], rounds=2,
            error="中止", job=dict(id="j2", method="puct", winner=0, calls=1,
                                  model="m", nodes=[dict(index=0, score=0.5, text="x", parent=None)]),
        )
        state["design"] = d
        panel = str(ui.view(ui.PANEL, state))
        self.assertNotIn("丢失", panel)


if __name__ == "__main__":
    unittest.main()
