"""Desktop confirmation, model identity and Evolve tool contracts. No provider calls."""
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from package.plugins.research import agent_tools, assist, design, experiment, extension, programs


def profile(identity):
    return dict(model_id=identity, alias=identity, is_default=identity == "other",
                model_client_config=dict(model_name="flash", api_base="https://" + identity + ".invalid",
                                         api_key="private-configuration"))


class AgentContract(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = dict(mode="evolve", active=0, page="evolve", branches=[dict(name="Q", notes=[])])
        self.snap = NS(exists=True, value=self.state, version=1)
        async def save(key, value, expected_version):
            self.assertEqual(expected_version, self.snap.version)
            self.snap.value = value
            self.snap.version += 1
        self.ops = NS(session=NS(model=AsyncMock(return_value=dict(selection=dict(type="model", id="chosen")))),
                      session_context=NS(session_id="case", metadata={}),
                      state=NS(get=AsyncMock(return_value=self.snap), set=save),
                      tool=NS(register=AsyncMock()))
        self.host = extension.Research()
        self.writer = profile("chosen")
        config = patch("jiuwenswarm.common.config.get_default_models", return_value=[profile("other"), self.writer])
        config.start()
        self.addCleanup(config.stop)

    async def start_grading(self, flags="", criteria="准确性：符合材料。\n结构：先写结论。"):
        import time
        sid = self.host.sid(self.ops)
        self.host.requests[sid] = ("req", time.monotonic())
        q = f"/evolve-design {flags} 写一段摘要，使用 llm_judge 评分，不得改用 custom_script。\n\n评分标准（冻结的 rubric）：\n{criteria}"
        event = NS(event_input=NS(turn_id="judge", text="你收到一条消息：\n" + json.dumps(
            dict(type="user input", origin_kind="external_user_authored", source="web", content=q))))
        await self.host.start(event, self.ops, AsyncMock())
        return self.host.inflight[sid]

    async def test_judge_honours_frozen_rubric_and_explicit_command(self):
        turn = await self.start_grading("--no-confirm --algorithm puct")
        self.assertFalse(turn.get("local_reply"))
        self.assertNotIn("design", self.snap.value)
        with patch.object(assist, "session_model", AsyncMock(return_value="chosen")):
            result = await agent_tools.invoke(self.host, self.ops, "create_evolve_run",
                dict(mode="llm_judge", statement="changed", rubric="rewritten", startingPointText="draft",
                     checkpointMode="auto", algorithm="openevolve"))
        self.assertEqual(result["status"], "queued")
        d = self.snap.value["design"]
        self.assertEqual(d["kind"], "text")
        self.assertEqual(d["algorithm"], "puct")
        self.assertEqual(d["rubric"], "准确性：符合材料。\n结构：先写结论。")
        self.assertEqual(d["status"], "running")
        self.assertEqual(d["request"], "req")
        self.assertEqual(turn["agent_action"], "evolve")

    async def test_rubric_is_neither_a_flag_nor_a_program(self):
        turn = await self.start_grading(criteria="不要出现 --no-confirm 字样。")
        for fields in (dict(mode="custom_script"), dict(designProgram=True)):
            answer = await agent_tools.invoke(self.host, self.ops, "create_evolve_run", fields)
            self.assertIn("error", answer)
            self.assertNotIn("design", self.snap.value)
        result = await agent_tools.invoke(self.host, self.ops, "create_evolve_run",
            dict(mode="llm_judge", statement="test", startingPointText="text", checkpointMode="auto"))
        self.assertEqual(result["status"], "design")

    def test_judge_request_requires_direct_instruction(self):
        for q in ("请说明 llm_judge", "/evolve-design 不要用 llm_judge", "/evolve-design 写程序"):
            self.assertIsNone(experiment.judge_request(q+"\n评分标准：llm_judge", []))
        request = experiment.judge_request("/evolve-design 使用 llm_judge\n量表："+"x"*481, [])
        self.assertIn("error", request)

    async def retry_fixture(self):
        await self.start_grading("--no-confirm")
        with patch.object(assist, "session_model", AsyncMock(return_value="chosen")):
            await agent_tools.invoke(self.host, self.ops, "create_evolve_run",
                dict(mode="llm_judge", statement="summary", startingPointText="first",
                     checkpointMode="auto", scaleMax=10))
        d = self.snap.value["design"]
        d.update(status="failed", judgeRequests=8,
                 error="基线 0.950 已达或接近 0.85，提升空间不足。请调整量表或基线后重试。")
        import time
        sid = self.host.sid(self.ops)
        self.host.requests[sid] = ("retry", time.monotonic())
        event = NS(event_input=NS(turn_id="retry", text="你收到一条消息：\n" + json.dumps(dict(
            type="user input", origin_kind="external_user_authored", source="web",
            content="按原量表重新启动搜索。"))))
        await self.host.start(event, self.ops, AsyncMock())
        self.assertEqual(self.host.inflight[sid]["grading"]["retry"], d["autoJudgeScope"])
        return d

    async def test_retry_keeps_id_rubric_and_prior_cost(self):
        d = await self.retry_fixture()
        with patch.object(assist, "session_model", AsyncMock(return_value="chosen")):
            result = await agent_tools.invoke(self.host, self.ops, "create_evolve_run",
                dict(mode="llm_judge", statement="change", rubric="rewritten",
                     startingPointText="second", checkpointMode="auto"))
        self.assertEqual(result["status"], "queued")
        after = self.snap.value["design"]
        for field in ("id", "rubric", "objective", "rounds", "algorithm", "model"):
            self.assertEqual(after[field], d[field])
        self.assertEqual(after["seed"], "second")
        self.assertEqual(after["priorProbes"][0]["calls"], 8)
        self.assertNotIn("error", after)
        self.assertNotIn("judgeRequests", after)

    async def test_judge_retry_rejects_new_task_budget_or_model(self):
        d = await self.retry_fixture()
        s = self.snap.value
        request = ("请按上面的两条标准作为冻结 rubric，使用 llm_judge 评分模式（由评分模型按 0-10 打分），"
                   "完成剩余检查点并启动搜索。不得改用 dataset_metric、custom_script 或 test_gate。")
        self.assertTrue(experiment.judge_retry(s, request))
        for q in (request.replace("0-10", "0-5"), request.replace("test_gate", "新任务"),
                  "继续", "按原量表继续搜索？", "不要按原量表继续搜索", "改成5轮，按原量表继续搜索"):
            self.assertIsNone(experiment.judge_retry(s, q))
        for changes in (dict(status="cancelled"), dict(ix=3), dict(autoJudgeScope=""),
                        dict(rubric="changed"), dict(progress=[1]), dict(priorProbes=[{}, {}])):
            self.assertIsNone(experiment.judge_retry(dict(s, design=dict(d, **changes)), "按原量表继续搜索"))
        for overrides in (dict(expansions=3), dict(mode="custom_script"), dict(sourceMaterial="new"),
                          dict(scaleMax=50), dict(startingPointText="first"), {}):
            with patch.object(assist, "session_model", AsyncMock(return_value="another")):
                reply = await agent_tools.invoke(self.host, self.ops, "create_evolve_run",
                    dict(dict(mode="llm_judge", statement="summary", startingPointText="second"), **overrides))
                self.assertIn("error", reply)
                self.assertEqual(self.snap.value["design"]["status"], "failed")

    def setup_budget(self):
        d = experiment.create(self.state, "优化无损压缩")
        d.update(step=2, input="data.txt", history=["target"], auto=True, request="original",
                 probe=dict(raw=2048, size=623, count=4))
        return d

    async def confirm_search(self):
        self.ops.ui = NS(render=AsyncMock())
        self.state.update(depth=5, budget=100, width=2)
        d = self.setup_budget()
        d.update(local=True, auto=False, algorithm="puct")
        await experiment.forward(d, self.ops)
        self.assertEqual(d["step"], 3)
        event = NS(event_input=NS(turn_id="launch", index=0, reason="completed",
            text="你收到一条消息：\n" + json.dumps(dict(type="user input",
                  origin_kind="external_user_authored", source="web", content="确认检查点3"))))
        await self.host.start(event, self.ops, AsyncMock())
        self.assertEqual(self.snap.value["design"]["status"], "running")
        self.host.launch = AsyncMock()
        return event

    async def test_confirm_reply_uses_saved_terminal_state_once(self):
        event = await self.confirm_search()
        async def finish(ops, d):
            self.snap.value["design"] = dict(d, status="done", result="留出数据集已复评")
        self.host.launch.side_effect = finish
        downstream = AsyncMock()
        for _ in range(2):
            output = await self.host.step(event, self.ops, downstream)
            self.assertEqual(output.answer, "留出数据集已复评")
        downstream.assert_not_awaited()
        await self.host.complete(event, self.ops, AsyncMock())
        self.host.launch.assert_awaited_once()

    async def test_confirm_reply_reports_failure_without_invoking_model(self):
        event = await self.confirm_search()
        async def fail(ops, d):
            self.snap.value["design"] = dict(d, status="failed", error="评估器未通过")
        self.host.launch.side_effect = fail
        downstream = AsyncMock()
        output = await self.host.step(event, self.ops, downstream)
        self.assertIn("评估器未通过", output.answer)
        downstream.assert_not_awaited()

    async def test_confirm_cannot_claim_another_attempt(self):
        event = await self.confirm_search()
        self.snap.value["design"]["launchTurn"] = "other"
        output = await self.host.step(event, self.ops, AsyncMock())
        self.assertIn("已切换", output.answer)
        await self.host.complete(event, self.ops, AsyncMock())
        self.host.launch.assert_not_awaited()

    async def test_settings_skip_model_and_topic_creation(self):
        self.state.update(mode="off", depth=5, budget=100, width=2, branches=[dict(name="主问题",notes=[])])
        event = NS(event_input=NS(turn_id="settings", index=0, text="你收到一条消息：\n" +
                   json.dumps(dict(type="user input", origin_kind="external_user_authored",
                                   source="web", content="/idea-tree 研究参数：水处理材料 快速"))))
        await self.host.start(event,self.ops,AsyncMock())
        invoke = AsyncMock()
        await self.host.step(event,self.ops,invoke)
        invoke.assert_not_awaited()
        saved=self.snap.value
        self.assertEqual((saved["mode"],saved["template"],saved["width"]),("tree","水处理材料",1))
        self.assertEqual(saved["branches"][0]["name"],"主问题")
        self.assertNotIn("research",saved["branches"][0])

    async def test_budget_only_on_short_confirmation(self):
        for message in ("确认", "核对预算", "确认检查点2"):
            d = self.setup_budget()
            self.snap.value = self.state
            event = NS(event_input=NS(turn_id=message, index=0, text="你收到一条消息：\n" +
                       json.dumps(dict(type="user input", origin_kind="external_user_authored",
                                       source="web", content=message))))
            await self.host.start(event,self.ops,AsyncMock())
            invoke = AsyncMock()
            await self.host.step(event, self.ops, invoke)
            invoke.assert_not_awaited()
            saved = self.snap.value["design"]
            self.assertEqual((saved["id"],saved["step"],saved["status"]), (d["id"],3,"design"))
            self.assertNotIn("launch",saved)
            self.assertFalse(saved["auto"])
            self.assertFalse(await experiment.message(self.snap.value,"确认",[],self.ops))
            self.assertEqual(saved["step"],3)

    async def test_same_name_does_not_pick_another_endpoint(self):
        d = self.setup_budget()
        await experiment.forward(d, self.ops)
        self.assertEqual(d["model"],"flash")
        self.assertEqual(programs.model_options(d)["writer"]["id"],"chosen")
        self.assertNotIn("private-configuration",json.dumps(d))
        self.assertNotIn("https://",json.dumps(d))
        self.writer["model_client_config"]["api_base"]="https://different.invalid"
        await experiment.forward(d,self.ops)
        self.assertEqual(d["step"],2)
        self.assertNotIn("launch",d)
        self.assertIn("已变化",d["error"])

    async def test_missing_profile_never_switches_to_default(self):
        d=self.setup_budget()
        self.ops.session.model.return_value=dict(selection=dict(type="model",id="gone"))
        await experiment.forward(d,self.ops)
        self.assertEqual(d["step"],2)
        self.assertIn("重新选择",d["error"])
        self.assertNotIn("writerRoute",d)

    def test_program_targets_before_text_and_codec_presets(self):
        for goal in ("写一对处理文本的 compress/decompress", "实现新的压缩算法", "写一对处理文本的 compress(text) 和 decompress(data) 函数",
                     "压缩文本，不许用 zlib、lzma、bz2", "文本报告，按 scipy.optimize 求解"):
            self.assertEqual(experiment.kind(goal),"unknown")
        self.assertEqual(experiment.kind("无损压缩，比较 zlib 参数"),"codec")
        self.assertEqual(experiment.kind("改写摘要"),"text")
        self.assertEqual(experiment.program_options("PUCT expansions=24, workers=3",{}),
                         dict(algorithm="puct",rounds=24,workers=3))
        self.assertEqual(experiment.program_options("16 次扩展、4 个 worker",{})["workers"],4)
        with self.assertRaises(programs.ExperimentError):
            experiment.program_options("expansions=3 workers=2",{})

    async def test_model_scoring_hints_reach_automatic_design(self):
        self.host.inflight[self.host.sid(self.ops)] = dict(user_query="创建实验", request_id="req")
        args = dict(algorithm="puct", designProgram=True, expansions=1, direction="minimize",
                    statement="优化积分", howScored="按平均绝对误差评分", metric="mae")
        reply = dict(contract="误差", baseline="def f(x): return x",
                     evaluator="import candidate\n# SCIENCE_AGENT_SHARDS SCIENCE_AGENT_RESULT mae",
                     bounds=[0, 20], metric="mae", direction="minimize")
        name = "create_evolve_run"
        with (patch.object(assist, "session_model", AsyncMock(return_value="chosen")),
              patch.object(assist, "configured_model", return_value={}),
              patch("package.plugins.research.runtime_client.model_answer", AsyncMock(
                  return_value={"content": json.dumps(reply)})) as call):
            for attempt in (args, dict(args, mode="custom_script")):
                self.snap.value.pop("design", None)
                self.host.inflight[self.host.sid(self.ops)].pop("agent_action", None)
                result = await agent_tools.invoke(self.host, self.ops, name, attempt)
                self.assertEqual(result["status"], "design")
                d = self.snap.value["design"]
                self.assertEqual((d["direction"], d["metric"], d["rounds"]), ("minimize", "mae", 1))
                self.assertFalse(d["auto"] or d.get("job"))
                self.assertIn(args["howScored"], call.await_args.args[1][1]["content"])
            with self.assertRaisesRegex(programs.ExperimentError, "direction"):
                await design.generate(self.ops, self.state, "优化", scoring={"direction": "maximize"})

    async def test_mixed_design_inputs_do_not_generate_or_execute(self):
        self.host.inflight[self.host.sid(self.ops)] = dict(user_query="创建实验", request_id="req")
        with patch.object(design, "generate", AsyncMock()) as generate:
            for conflict in (dict(mode="llm_judge"), dict(local=True), dict(samplePath="input.txt"),
                             dict(mode="custom_script", startingPointText="pass"), dict(metric="无效"),
                             dict(evaluatorPath="eval.py"), dict(manifestPath="run.json")):
                result = await agent_tools.invoke(self.host, self.ops, "create_evolve_run",
                    dict(designProgram=True, statement="test", **conflict))
                self.assertIn("error", result)
                self.assertNotIn("design", self.snap.value)
            generate.assert_not_awaited()

    async def test_agent_supplied_program_requires_review(self):
        self.host.inflight[self.host.sid(self.ops)]=dict(user_query="创建一个实验",request_id="req")
        params=dict(mode="custom_script", statement="Implement a real sum", howScored="normalised error",
                    startingPointText="def total(x): return sum(x)", workers=4,expansions=16,
                    evaluatorSource="import os,json,candidate\nshards=os.environ['SCIENCE_AGENT_SHARDS']\n"
                        "score=float(candidate.total([1,2])==3)\n"
                        "json.dump(dict(valid=True,metrics=dict(score=score)),open(os.environ['SCIENCE_AGENT_RESULT'],'w'))",
                    algorithm="openevolve",checkpointMode="auto")
        raw=NS(tool_name="create_evolve_run",arguments=json.dumps(params))
        self.assertEqual(agent_tools._event_arguments(raw,raw.tool_name),params)
        result=await agent_tools.invoke(self.host,self.ops,raw.tool_name,params)
        draft=self.snap.value["design"]
        self.assertEqual(result["status"],"design")
        self.assertFalse(draft["auto"])
        self.assertEqual((draft["workers"],draft["rounds"],draft["step"]),(4,16,1))
        self.assertEqual(design.frozen(draft), [params["startingPointText"],params["evaluatorSource"]])
        draft["draft"]["baseline"]+="\n# edit"
        with self.assertRaises(programs.ExperimentError):
            design.frozen(draft)

    async def test_reasoning_policy_matches_preview_and_approved_run(self):
        self.writer["model_config_obj"] = {"reasoning_level":"low"}
        route = assist.judge_route("chosen")
        with patch("openjiuwen.core.foundation.llm.get_reasoning_capability",
                   return_value=NS(options=("off","low","medium","high"))):
            preview = await agent_tools.session_lookup(self.ops, "get_evolve_budget", {})
            self.assertEqual(preview["thinking"], dict(effective="enabled",effort="low"))
            self.assertEqual(preview["perCallCeiling"], dict(puct=96000,openevolve=128000))
            self.assertEqual(preview["totalTokenCap"], 600000)
            d = self.setup_budget()
            d.update(kind="program", algorithm="puct", input="case.json", metric="score",
                     direction="maximize", probe=dict(backend="test",value=0.25))
            await experiment.forward(d,self.ops)
            self.assertEqual(d["step"],3)
            self.assertEqual(programs.budget(d)["maxTokensPerCall"],preview["perCallCeiling"]["puct"])
            self.assertEqual(programs.model_options(d)["generation"]["reasoningLevel"],"low")
            self.assertIn("96,000",programs.describe(d))
            self.assertIn("推理设置：低",programs.describe(d))
            before=extension.checkpoint_token(d)
            self.writer["model_config_obj"]["reasoning_level"]="high"
            changed=assist.generation_policy(route,{})
            self.assertNotEqual(before,extension.checkpoint_token(dict(d,generation=changed)))
            self.assertEqual(programs.model_options(d)["generation"]["reasoningLevel"],"low")
            quiet=await agent_tools.session_lookup(self.ops,"get_evolve_budget",{"thinking":"disabled"})
            self.assertEqual(quiet["thinking"],dict(effective="disabled"))
            self.assertEqual(quiet["perCallCeiling"]["puct"],16000)
            self.assertIn("error",await agent_tools.session_lookup(self.ops,"get_evolve_budget",{"thinking":"maybe"}))
            auto=assist.generation_policy(route,{"thinking":"auto"})
            self.assertIsNone(auto["reasoningLevel"])
        with patch("openjiuwen.core.foundation.llm.get_reasoning_capability",return_value=NS(options=("low",))):
            on=await agent_tools.session_lookup(self.ops,"get_evolve_budget",{"thinking":"disabled"})
            self.assertEqual(on["thinking"]["effective"],"enabled")
            self.assertIn("note",on["thinking"])
            self.assertEqual(on["perCallCeiling"]["puct"],96000)

    def test_split_card_and_manifest_validation(self):
        for patch_fields in (dict(rolloutShards=3), dict(gateShards=7), dict(testShards=65),
                             dict(rolloutShards=13), dict(seed=True), dict(shardRows=0),
                             dict(trainRows=False), dict(unexpected=2)):
            split = dict(programs.TUTORIAL, **patch_fields)
            call = NS(tool_name="create_evolve_run", arguments=dict(mode="custom_script", split=split))
            self.assertIsNone(agent_tools._event_arguments(call, call.tool_name))
            with self.assertRaises(programs.ExperimentError):
                programs.split_rules(dict(split=split))
        for split in (None, {}, [], dict(seed=1)):
            with self.assertRaises(programs.ExperimentError):
                programs.split_rules(dict(split=split))
        split = dict(programs.TUTORIAL, seed=2**31, trainRows=None)
        call = NS(tool_name="create_evolve_run", arguments=dict(mode="custom_script", split=split))
        self.assertEqual(agent_tools._event_arguments(call, call.tool_name), call.arguments)
        src = dict(objective="measure",baseline="b.py",evaluator="e.py",split=split)
        self.assertEqual(programs.parse_manifest(json.dumps(src))[0]['split'], split)

    def test_export_uses_the_frozen_permutation_including_legacy_drafts(self):
        from package.plugins.research import evidence, lab
        from package.plugins.research.sciencediscovery_evolve.shard_roles import cases_for
        for split in (None, dict(programs.TUTORIAL, seed=42), dict(programs.TUTORIAL,testShards=0)):
            sources = {"baseline.py":"pass", "candidate.py":"n=1", "evaluate.py":"score"}
            job = dict(nodes=[dict(index=0,sha=lab.digest("pass"))],
                       bounds=[0,1],direction="maximize",metric="score")
            if split:
                job['split'] = split
            job['scorecard'] = programs.card(job, "score")['hash']
            evidence._script_replay(sources, job, [0,1], "demo")
            replay = json.loads(sources['replay.json'])
            self.assertEqual(replay.get('split'),split)
            gate = programs.script_cases(job,programs.script_slots(job,'gate'))
            test = programs.script_cases(job,programs.script_slots(job,'test'))
            self.assertTrue(set(gate).isdisjoint(test))
            if not split:
                self.assertEqual(test,cases_for([8,9],10,0))
            else:
                self.assertEqual(len(gate),12)
                self.assertEqual(test,cases_for(range(18,18+split['testShards']),18+split['testShards'],split['seed']))

    async def test_tutorial_confirmation_does_not_skip_or_reuse_budget(self):
        from package.plugins.research import runtime_client
        draft = design.validate(dict(contract="demo", baseline="x=1",
                      evaluator="import candidate\n# SCIENCE_AGENT_SHARDS SCIENCE_AGENT_RESULT score",
                      metric="score", direction="maximize", bounds=[0,1],split=programs.TUTORIAL))
        d = design.prepare(self.state,"improve",draft,"model",3,1,"puct",None,workflow="test")
        command = "你决定，按文档推荐规模直接跑；使用 PUCT，完成余下检查点并启动搜索。"
        for msg in ("不要"+command, "解释一下"+command, command+"是否可行？"):
            self.assertFalse(await experiment.message(self.state,msg,[],self.ops))
        self.assertEqual(d['step'],1)
        with patch.object(runtime_client,'one',AsyncMock(return_value=dict(backend='test',value=0.25))) as probe:
            self.assertTrue(await experiment.message(self.state,command,[],self.ops))
            self.assertEqual((d['step'],d['rounds'],d['workers']),(2,16,4))
            self.assertIn("6、12、6",programs.describe(d))
            probe.assert_awaited_once()
            self.assertTrue(await experiment.message(self.state,command,[],self.ops))
            self.assertEqual(d['step'],3)
            d.update(workers=1,rounds=1)
            self.assertTrue(await experiment.message(self.state,command,[],self.ops))
            self.assertEqual((d['step'],d['rounds'],d['workers']),(3,16,4))
            self.assertNotIn("launch", d)
            self.assertTrue(await experiment.message(self.state,command,[],self.ops))
            self.assertTrue(d["launch"])
        key = extension.checkpoint_token(d)
        d["split"]["seed"] += 1
        self.assertNotEqual(extension.checkpoint_token(d),key)
        with self.assertRaises(programs.ExperimentError):
            design.frozen(d)
