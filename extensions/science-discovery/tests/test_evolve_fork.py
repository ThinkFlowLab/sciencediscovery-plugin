from copy import deepcopy
import unittest

from package.plugins.research import design, experiment, extension as ui, lab, programs


class ContinueWinner(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = s = dict(mode="evolve", active=0, branches=[dict(name="Q", notes=[])])
        obj = dict(contract="f()", baseline="def f(): return 1", metric="loss",
                   evaluator="# SCIENCE_AGENT_SHARDS SCIENCE_AGENT_RESULT candidate loss",
                   bounds=[0, 10], direction="minimize")
        d = experiment.create(s, "f()")
        d.update(kind="program", input="会话实验草案", draft=obj, metric=obj["metric"],
                 direction=obj["direction"], bounds=obj["bounds"], step=4, model="test",
                 extended=True, rounds=5, files=["baseline.py", "evaluate.py"],
                 hashes=[design.digest(obj), lab.digest(obj["baseline"]), lab.digest(obj["evaluator"])])
        code = "def f(): return 0"
        job = dict(id="old", winner=1, objective=d["objective"],
                   scorecard=programs.card(d, obj["evaluator"])["hash"], model="test", method="puct",
                   test=[1, 0], calls=2, provider="model", metric="loss", direction="minimize",
                   nodes=[dict(index=0, score=0, text=obj["baseline"], sha=d["hashes"][1]),
                          dict(index=1, text=code, sha=lab.digest(code), score=1)],
                   files=dict(zip([d["input"], *d["files"]], d["hashes"])))
        experiment.save(s, d, job)

    async def test_only_code_and_evaluator_carry_forward(self):
        s = self.state
        prior = deepcopy(s)
        self.assertIn("沿用优选", str(ui.composer_controls(s)))
        d = await design.from_winner(None, s)
        self.assertNotEqual(d["id"], prior["design"]["id"])
        self.assertFalse(d["local"] or d["auto"] or d.get("extended"))
        self.assertNotIn("model", d)
        self.assertEqual((d["step"], d["rounds"], d["status"]), (1, 1, "design"))
        self.assertEqual(design.frozen(d), [prior["versions"][0]["text"],
                                           prior["design"]["draft"]["evaluator"]])
        self.assertEqual(d["baselineSource"]["sha"], prior["versions"][0]["sha"])
        self.assertEqual(prior["versions"], s["versions"])
        self.assertEqual(prior["experiments"], s["experiments"])
        self.assertNotIn("ed_fork_", str(ui.composer_controls(s)))

    async def test_guards(self):
        for path in (("versions", 0, "sha"), ("design", "job", "nodes", 1, "text"),
                     ("design", "draft", "evaluator"), ("design", "ix"), ("mode",)):
            s = deepcopy(self.state)
            target = s
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = "modified"
            before = deepcopy(s)
            with self.assertRaises(programs.ExperimentError):
                await design.from_winner(None, s)
            self.assertEqual(before, s)

    async def test_program_controls_echo_only_current_settings(self):
        s = self.state
        d = await design.from_winner(None, s)
        for text, expected in (("改用 OpenEvolve", "OpenEvolve"), ("改为 2 次扩展", "2 次扩展"),
                               ("提高预算", "提高预算"), ("改用 PUCT", "PUCT")):
            self.assertTrue(await experiment.message(s, text, [], None))
            self.assertIn(expected, experiment.draft_reply(d))
            self.assertIn("搜索需要单独确认", experiment.draft_reply(d))
        self.assertNotIn("OpenEvolve", experiment.draft_reply(d))
        self.assertFalse(await experiment.message(s, "为什么用 PUCT？", [], None))
        self.assertEqual(d["step"], 1)

    async def test_select_previous_candidate_by_index_and_reset_consent(self):
        s = self.state
        j = s["experiments"][0]
        code = "def f(): return 2"
        j["nodes"].append(dict(index=3, text=code, sha=lab.digest(code), score=0.8))
        s["versions"][0]["judgment"]["nodes"].append(dict(index=3, sha=lab.digest(code), score=0.8))
        prior = deepcopy(s)
        d = experiment.create(s, "")
        d["source_job"] = j["id"]
        self.assertIn("#3 · 候选", str(ui.composer_controls(s)))
        with self.assertRaises(programs.ExperimentError):
            await design.from_history(None, s, j["id"], 2)
        fork = await design.from_history(None, s, j["id"], 3)
        self.assertEqual(fork["draft"]["baseline"], code)
        self.assertEqual(fork["author"], "沿用 v1 候选 #3")
        self.assertFalse(fork["baselineSource"]["selected"])
        self.assertEqual((fork["step"], fork["rounds"], fork["auto"]), (1, 1, False))
        self.assertEqual(prior["experiments"], s["experiments"])
        self.assertEqual(prior["versions"], s["versions"])
        self.assertFalse(design.history(s))
        self.assertNotIn("选基线", str(ui.composer_controls(s)))

    async def test_history_integrity_and_branch_guards(self):
        for path in (("active",), ("mode",), ("design", "status"),
                     ("versions", 0, "judgment", "nodes", 0, "sha"),
                     ("experiments", 0, "nodes", 0, "text"), ("export_drafts",)):
            s = deepcopy(self.state)
            target = s
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = {} if path[-1] == "export_drafts" else "changed"
            before = deepcopy(s)
            with self.assertRaises(programs.ExperimentError):
                await design.from_history(None, s, "old", 0)
            self.assertEqual(before, s)

    async def test_project_source_changed_then_restored(self):
        import json
        from types import SimpleNamespace

        s = self.state
        d = s["design"]
        obj = d["draft"]
        files = {
            "work/run.json": json.dumps(dict(
                objective="f()", metric="loss", direction="minimize", range=[0, 10],
                baseline="start.py", evaluator="measure.py", candidates=["new.py"])),
            "work/start.py": obj["baseline"],
            "work/measure.py": obj["evaluator"],
            "work/new.py": s["versions"][0]["text"],
        }

        async def read_file(*, path):
            return {"status": "ready", "file": {"content": files[path]}}

        ops = SimpleNamespace(session=SimpleNamespace(read_file=read_file))
        meta, _ = await programs.load(ops, "work/run.json")
        j = s["experiments"][0]
        record = s["versions"][0]["judgment"]
        record["sample"] = meta["input"]
        j["files"] = record["files"] = dict(zip([meta["input"], *meta["files"]], meta["hashes"]))
        before = deepcopy(s)
        for path, value in list(files.items()):
            # Even whitespace-only changes to a manifest or sibling candidate invalidate the run.
            files[path] = value + "\n"
            with self.assertRaisesRegex(programs.ExperimentError, "原实验文件已变化"):
                await design.from_history(ops, s, j["id"], 0)
            self.assertEqual(before, s)
            files[path] = value
        fork = await design.from_history(ops, s, j["id"], 0)
        self.assertEqual(fork["author"], "沿用 v1 基线 #0")
        self.assertEqual(design.frozen(fork), [obj["baseline"], obj["evaluator"]])
        self.assertEqual(fork["step"], 1)
        self.assertFalse(fork["auto"] or fork.get("extended") or fork["local"])

    async def test_interrupted_program_sources_stay_out_of_status_and_require_approval(self):
        for status in ("cancelled", "failed"):
            s = deepcopy(self.state)
            d = s["design"]
            d.pop("job")
            d.pop("version")
            d.update(status="running", probe=dict(value=1))
            source = "def f(): return 42"
            experiment.record_progress(d, dict(index=0, score=0))
            experiment.record_progress(d, dict(index=2, programSource=source, score=0.75,
                                               sha=lab.digest(source)))
            self.assertFalse(design.interrupted(s))
            d["status"] = status
            self.assertNotIn(source, str(d["progress"]))
            self.assertNotIn(source, str(experiment.summary(d)))
            self.assertIn("本次 · 候选 #2", str(ui.composer_controls(s)))
            self.assertNotIn(source, str(ui.composer_controls(s)))
            previous = deepcopy(s)
            for run_id, index in ((d["id"], 0), (d["id"], 1), ("stale", 2), (d["id"], True)):
                with self.assertRaises(programs.ExperimentError):
                    await design.from_interrupted(None, s, run_id, index)
            d["checkpointSources"]["2"] += " "
            with self.assertRaises(programs.ExperimentError):
                await design.from_interrupted(None, s, d["id"], 2)
            d["checkpointSources"]["2"] = source
            self.assertEqual(previous, s)
            fork = await design.from_interrupted(None, s, d["id"], 2)
            self.assertEqual(fork["draft"]["baseline"], source)
            self.assertEqual(fork["baselineSource"]["interrupted"], d["id"])
            self.assertNotIn("version", fork["baselineSource"])
            self.assertEqual((fork["step"], fork["rounds"], fork["auto"]), (1, 1, False))
            self.assertEqual(s["experiments"], previous["experiments"])
            self.assertEqual(s["versions"], previous["versions"])

    async def test_no_fork_from_legacy_or_unverified_progress(self):
        s = self.state
        d = s["design"]
        d.pop("job")
        d.update(status="cancelled", probe=dict(value=1))
        experiment.record_progress(d, dict(index=2, score=0.3, sha="123"))
        experiment.record_progress(d, dict(index=3, score=0.5, sha="456", programSource="invalid"))
        self.assertFalse(design.interrupted(s))
        self.assertNotIn("checkpointSources", d)

    async def test_recent_interrupted_programs_survive_replacement_without_grants(self):
        from package.plugins.research import recovery
        s = self.state
        initial = deepcopy(s["design"])
        initial.pop("job")
        initial.pop("version")
        code = "def f(): return 42"
        for i in range(4):
            d = deepcopy(initial)
            s["design"] = d
            d.update(id=f"aborted{i}", status="failed", interruption=True,
                     probe=dict(value=1), pendingModel=dict(number=1), error="disconnected")
            experiment.record_progress(d, dict(index=2, programSource=code, score=0.75,
                                               sha=lab.digest(code)))
            d["worker"] = "previous"
            experiment.create(s, "")
        records = s["interruptedRuns"]
        self.assertEqual([x["id"] for x in records], ["aborted1", "aborted2", "aborted3"])
        for x in records:
            self.assertFalse({"worker", "auto", "local", "launch", "model", "extended",
                              "pendingModel", "request", "source_job"} & x.keys())
        self.assertEqual(recovery.clean(s)["interruptedRuns"], records)
        self.assertIn("中止 1 · PUCT", str(ui.composer_controls(s)))
        s["design"]["source_job"] = "aborted2"
        self.assertIn("#2 · 候选", str(ui.composer_controls(s)))
        self.assertNotIn(code, str(ui.composer_controls(s)))
        for key in ["active", "mode"]:
            copy = deepcopy(s)
            copy[key] = "changed"
            with self.assertRaises(programs.ExperimentError):
                await design.from_interrupted(None, copy, "aborted2", 2)
        with self.assertRaises(programs.ExperimentError):
            await design.from_interrupted(None, s, "aborted0", 2)
        fork = await design.from_interrupted(None, s, "aborted2", 2)
        self.assertEqual(fork["draft"]["baseline"], code)
        self.assertFalse(fork["auto"] or fork.get("extended") or fork["local"])
        self.assertFalse(design.previous_interruptions(s))
        with self.assertRaises(programs.ExperimentError):
            await design.from_interrupted(None, s, "aborted3", 2)

    async def test_interruption_reports_only_safe_connection_details(self):
        from unittest.mock import patch, AsyncMock
        from websockets.exceptions import ConnectionClosedError
        from package.plugins.research import runtime_client
        for exc in (ConnectionError("private"), ConnectionClosedError(None, None)):
            with patch.object(runtime_client, "run_job", AsyncMock(side_effect=exc)):
                with self.assertRaises(programs.SearchDisconnected) as raised:
                    await runtime_client.run("evolve_run", {}, None, None, None)
                self.assertIn("连接已断开", str(raised.exception))
                self.assertNotIn("private", str(raised.exception))


class DatasetFork(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import json
        from types import SimpleNamespace
        self.s = s = dict(mode="evolve", active=0, branches=[dict(name="Q", notes=[])])
        spec = dict(mode="dataset_metric", objective="Predict y", baseline="base.py",
                    datasetPath="data.csv", targetColumn="y", metric="mae", direction="minimize",
                    candidates=["a.py"], split=dict(rolloutShards=4, gateShards=8,
                                                   testShards=2, seed=0, shardRows=2))
        self.files = dict(zip(("run.json", "data.csv", "base.py", "a.py"),
                          (json.dumps(spec), "x,y\n" + "".join(f"{i},{i*2}\n" for i in range(40)),
                           "base", "best")))
        async def read_file(*, path):
            return dict(status="ready", file={"content": self.files[path]})
        self.ops = SimpleNamespace(session=SimpleNamespace(read_file=read_file))
        meta, data = await programs.load(self.ops, "run.json")
        d = experiment.create(s, "predict")
        d.update(kind="program", step=4, model="project", extended=True, **meta)
        job = dict(id="old", winner=1, objective=d["objective"], dataset=d["dataset"],
                   scorecard=programs.card(d, data[1])["hash"], model="project", method="puct",
                   test=[1, 0], calls=0, provider="project", metric="mae", direction="minimize",
                   nodes=[dict(index=i, score=i, text=code, sha=lab.digest(code))
                          for i, code in enumerate(("base", "best"))],
                   files=dict(zip([d["input"], *d["files"]], d["hashes"])))
        experiment.save(s, d, job)

    async def test_dataset_keeps_split_and_replaces_only_baseline(self):
        old = deepcopy(self.s)
        d = await design.from_winner(self.ops, self.s)
        self.assertEqual(d["step"], 1)
        self.assertEqual(d["workers"], 1)
        self.assertFalse(d["local"] or d.get("extended") or d.get("model") or d.get("probe"))
        self.assertEqual(d["dataset"], old["design"]["dataset"])
        self.assertIn("核对基线代码", str(ui.view(ui.ABOVE, self.s)))
        self.assertTrue(design.source(d).endswith("best"))
        self.assertNotIn("x,y", str(d))
        self.assertEqual(await programs.frozen(self.ops, d), ["best", self.files["data.csv"]])
        self.assertEqual(old["versions"], self.s["versions"])

    async def test_history_dataset_keeps_branch_and_rechecks_inputs(self):
        d = await design.from_history(self.ops, self.s, "old", 0)
        self.assertFalse(d["baselineSource"]["selected"])
        self.assertEqual(d["datasetSeed"], "base")
        for key in self.files:
            self.files[key] += "\n"
            with self.assertRaises(programs.ExperimentError):
                await programs.frozen(self.ops, d)
            self.files[key] = self.files[key][:-1]
        for field in ("datasetSeed", "metric"):
            with self.assertRaises(programs.ExperimentError):
                await programs.frozen(self.ops, dict(d, **{field:"tampered"}))

    async def test_mismatch_does_not_replace_completed_run(self):
        self.s["versions"][0]["judgment"]["scorecard"] = "wrong"
        before = deepcopy(self.s)
        with self.assertRaises(programs.ExperimentError):
            await design.from_winner(self.ops, self.s)
        self.assertEqual(before, self.s)
