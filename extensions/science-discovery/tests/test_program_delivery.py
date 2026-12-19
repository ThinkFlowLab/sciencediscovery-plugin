"""Publication rules in the pinned test/helpers/evolve-result.mjs."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import experiment, extension as ui, lab, search_service


class ProgramDelivery(unittest.TestCase):
    def test_skipped_delivery_keeps_replay_and_no_new_version(self):
        for status, winner, reason, caption in (
            ("budget_exhausted", 1, "budget_exhausted", "预算停止"),
            ("budget_exhausted", 0, "budget_exhausted", "预算停止"),
            ("succeeded", 0, "seed_won", "保留基线"),
        ):
            with self.subTest(status=status, winner=winner):
                design = dict(ix=0, id="d", objective="test", step=4, status="running",
                              kind="program", algorithm="puct", metric="saving", rounds=16,
                              direction="maximize", version=2)
                state = dict(mode="evolve", page="evolve", active=0,
                             branches=[dict(notes=[])], design=design,
                             versions=[dict(id=2)])
                job = dict(id="job", metric="saving", method="puct", objective="test",
                           winner=winner, searchStatus=status, test=[0, winner],
                           stop=status if status == "budget_exhausted" else "rounds",
                           model="test", calls=12, provider="model", scorecard="card",
                           nodes=[dict(index=i, score=int(i == winner), parent=0 if i else None,
                                       text=t, label=t, sha=lab.digest(t))
                                  for i, t in enumerate(("baseline", "candidate"))])
                experiment.save(state, design, job)
                self.assertEqual(design["status"], "done")
                self.assertNotIn("version", design)
                self.assertNotIn("version", job)
                self.assertEqual(state["versions"], [dict(id=2)])
                self.assertEqual(experiment.search_summary(job)["deliverySkipped"], reason)
                self.assertIn("未发布", design["result"])
                board = str(ui.view(ui.PANEL, state))
                self.assertIn(caption, board)
                controls = str(ui.composer_controls(state))
                self.assertIn(caption, controls)
                self.assertNotIn("已完成 · 查看结果", controls)
                self.assertIn("ed_replay", board)
                self.assertNotIn("ed_trace", board)
                replay = search_service.replay(dict(method="puct", judged=state["experiments"]))
                self.assertEqual(replay["selected"], winner)
                self.assertIsNone(replay.get("version"))
