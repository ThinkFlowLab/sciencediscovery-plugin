import json, sys, unittest, threading
from types import SimpleNamespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import ideas, search_service, lab, memory, composer


class Local:
    async def invoke(self, msgs):
        p = json.loads(msgs[-1]["content"])
        if "selectedParentIds" in p:
            v = dict(
                candidates=[
                    dict(
                        parentId=p["selectedParentIds"][0],
                        direction="温度观测",
                        hypothesis=f"假设 {p['round']}",
                        explorationType="explore",
                        rationale="核实同期样本",
                    )
                ],
                reason="需要比较",
            )
        elif "perspective" in p:
            v = dict(
                text="需要实测",
                score={
                    "scientificValidity": 8,
                    "evidenceReadiness": 6,
                    "feasibility": 7,
                }[p["perspective"]],
            )
        elif "assessments" in p:
            v = dict(
                text="没有实测证据",
                strengths=[],
                failureModes=[],
                uncertainties=[],
                evidenceGaps=[],
                recommendedNextMoves=[],
                constraintFlags=[],
                confidence=0.5,
            )
        else:
            v = dict(text="同期对比")
        return SimpleNamespace(content=json.dumps(v))


class Native(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s = dict(
            mode="tree",
            page="tree",
            depth=5,
            width=2,
            budget=100,
            active=0,
            branches=[dict(name="城市绿地如何影响热岛强度？", notes=["同期温度"])],
        )

    async def test_engine(self):
        s = self.s
        for i in range(3):
            await ideas.execute(s, ideas.plan(s), "fixture", Local())
            r = s["branches"][0]["research"]
            self.assertEqual(r["status"], "paused" if i < 2 else "completed")
            self.assertEqual(r["round"], i + 1)
            self.assertEqual(s["versions"][i]["idea"]["score"], 7.05)
            self.assertTrue(r["nodes"][0]["insight"])
            s["branches"][0]["notes"].clear()
            self.assertEqual(s["versions"][i]["sources"], ["同期温度"])
        self.assertIsNone(ideas.plan(s))
        self.assertEqual(
            len([v for v in memory.project(s)["nodes"] if v["kind"] == "评审"]), 9
        )
        self.assertEqual(len(r["nodes"]), 6)


    def test_lookup(self):
        self.assertEqual(
            composer.bibliography("查文献 arxiv：urban heat"), ("arxiv", "urban heat")
        )
        self.assertFalse(composer.bibliography("引述 查文献：text"))
        self.assertFalse(composer.bibliography("查文献：q\nprivate"))

    def test_snapshot(self):
        self.s["mode"] = "literature"
        b = self.s["branches"][0]
        b["papers"] = dict(
            query="test",
            source="crossref",
            rows=[
                dict(
                    title="Example",
                    identifier="x",
                    url="https://doi.org/x",
                    abstract="a",
                )
            ],
        )
        lab.save(self.s, "x", "answer")
        b["papers"]["rows"][0]["title"] = "changed"
        row = self.s["versions"][0]["literature"]["rows"][0]
        self.assertNotIn("abstract", row)
        self.assertEqual(row["title"], "Example")

    def test_engines(self):
        def complete(judge, p):
            if judge:
                return "7" if "new draft" in p else "3" if "old draft" in p else "0"
            return "improved\n\n```\nnew draft\n```"

        for method in ["puct", "open"]:
            j = search_service.search(
                dict(
                    seed="old draft",
                    method=method,
                    rubric="clarity",
                    objective="improve",
                    rounds=1,
                ),
                complete,
                threading.Event(),
            )
            r = search_service.replay(dict(method=method, judged=[j]))
            self.assertTrue(r["judge"])
            self.assertEqual(r["items"][r["selected"]]["text"], "new draft")
            self.assertTrue(1 < j["calls"] <= 40)


class CompletedTree(unittest.IsolatedAsyncioTestCase):
    async def test_no_duplicate_version_when_budget_exhausted(self):
        state = dict(
            mode="tree",
            active=0,
            width=1,
            depth=1,
            budget=2,
            branches=[dict(name="城市气温", notes=["资料"])],
        )
        data = ideas.plan(state)
        r = ideas.start(data, "test")
        r["materials"] = json.dumps(
            dict(context=json.loads(r["materials"]), evidence="旧记录")
        )
        state["branches"][0]["research"] = r
        await ideas.execute(state, ideas.plan(state), "test", Local())
        record = state["branches"][0]["research"]
        self.assertEqual(record["status"], "completed")
        self.assertEqual(len(state["versions"]), 1)
        self.assertIn("旧记录", state["versions"][0]["sources"][-1])

        async def resume(*args):
            return 0

        result = await ideas.execute(
            state, dict(id=record["id"]), "test", None, backend=resume
        )
        self.assertIn("没有新增", result)
        self.assertEqual(len(state["versions"]), 1)
