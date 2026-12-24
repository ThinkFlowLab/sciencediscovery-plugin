import unittest
from types import SimpleNamespace
from jiuwenswarm.extensions_v2.webui.schema import validate_root
from package.plugins.research import extension as ui, memory


class NativeEntry(unittest.TestCase):
    def setUp(self):
        self.state = ui.unpack(SimpleNamespace(exists=False))

    def test_tree_progress_is_read_only_and_branch_scoped(self):
        import copy
        s=self.state
        b=s["branches"][0]
        for q in ("查看研究进度","研究树进度怎么样，继续研究","刚才研究进展如何","研究树怎么用"):
            self.assertIsNone(ui.tree_progress(s,q))
        self.assertIn("没有可查询",ui.entry_guide(s,"查看研究树进度",[]))
        b.update(objective="test")
        self.assertIn("待启动",ui.tree_progress(s,"Idea Tree 状态？"))
        b["research"]=dict(status="paused",round=1,settings=dict(maxRounds=3),version=2,
                           calls=7,batch=[],nodes=[{},dict(kind="candidate",score=0,status="done")])
        before=copy.deepcopy(s)
        result=ui.entry_guide(s,"研究树进度怎么样？",[])
        for value in ("已暂停","第 1 / 3 轮","2 个节点","已评分 1 个候选","v2","7 次"):
            self.assertIn(value,result)
        self.assertEqual(s,before)
        s["branches"].append(dict(name="主问题"))
        s["active"]=1
        self.assertIn("没有可查询",ui.entry_guide(s,"查研究树状态",[]))
        s["active"]=0
        b["research"].update(status="completed",reason="Candidate or node limit reached")
        self.assertIn("节点数已达上限",ui.tree_progress(s,"研究树进展"))
        b["study_error"]="模型连接失败"
        self.assertIn("模型连接失败",ui.tree_progress(s,"研究树进展"))
        s.update(mode="tree",idea_live=dict(message="第 2 轮 · 评估",token="hidden"))
        before=copy.deepcopy(s)
        live=ui.entry_guide(s,"刚才的研究进展如何",[])
        self.assertIn("第 2 轮 · 评估",live)
        for value in ("hidden","7 次","模型连接失败"):
            self.assertNotIn(value,live)
        self.assertEqual(s,before)
        self.assertIsNone(ui.entry_guide(s,"查看研究树进度",["other"]))

    def test_bare_skill_usage_never_activates_or_resets_a_design(self):
        import copy
        s=self.state
        for mode in ("off","evolve"):
            if mode=="evolve":
                ui.experiment.create(s,"改写摘要")
            s["picker"]="carry"
            before=copy.deepcopy(s)
            for name in ("evolve-design","sd-idea-tree-team","literature-searcher"):
                self.assertTrue(ui.bare_skill_help(s,name))
                self.assertEqual(s,before)

    def test_empty_native_skills_open_local_guides_without_runs(self):
        from package.plugins.research import conversation
        for key, mode in (("idea-tree-team", "tree"), ("evolve-design", "evolve"),
                          ("literature-searcher", "literature")):
            for text in ("", key, "\ufeff"+key+"\u200b：", "/"+key):
                s=ui.unpack(SimpleNamespace(exists=False))
                reply=ui.entry_guide(s,text,[key])
                self.assertTrue(reply)
                self.assertEqual(s["mode"],mode)
                self.assertFalse(s.get("design") or s.get("versions"))
                self.assertTrue(validate_root(ui.composer_controls(s)).ok)
        s=self.state
        guide=ui.entry_guide(s,"研究树",[])
        command=guide.split("`")[1]
        _, kind=conversation.prepare(s,command,[])
        self.assertEqual(kind,"local")
        self.assertEqual(s["branches"][0]["name"],command.split("。")[1])

    def test_guide_is_not_an_approval_or_a_topic_detector(self):
        import copy
        s=self.state
        for q,skills in (("研究树怎么用",[]),("程序演进实验结果",[]),("科研帮助",["other"]),
                         ("",["other"]),("",["evolve-design","idea-tree-team"]),
                         ("evolve-design改写一份摘要",["evolve-design"]),
                         ("--no-confirm",["evolve-design"])):
            self.assertIsNone(ui.entry_guide(s,q,skills))
        self.assertIn("/idea-tree-team",ui.entry_guide(s,"科研帮助",[]))
        self.assertEqual(s["mode"],"off")
        old=ui.experiment.create(s,"改写摘要")
        saved=copy.deepcopy(old)
        self.assertIn("保留",ui.entry_guide(s,"",["evolve-design"]))
        self.assertEqual(s["design"],saved)
        old["status"]="running"
        self.assertIn("仍在进行",ui.entry_guide(s,"研究树",[]))
        self.assertEqual(s["mode"],"evolve")

    def test_linked_board_surfaces_manifest_goal_before_long_hypothesis(self):
        hypothesis = "非常长的假设" * 100
        for sep in (" · ", "\n"):
            d = dict(objective=hypothesis + sep + "测量分组误差",
                     link=dict(number=9, hypothesis=hypothesis))
            heading = str(ui.experiment_heading(d))
            self.assertIn("研究树 · 节点 9", heading)
            self.assertLess(heading.index("测量分组误差"), heading.index("非常长"))
            self.assertNotIn(hypothesis, heading)
            self.assertEqual(d["objective"], hypothesis + sep + "测量分组误差")
        self.assertIn("普通实验", str(ui.experiment_heading(dict(objective="普通实验"))))

    def test_saved_titles_keep_identifiers_inside_one_code_span(self):
        row = ui.continuity.list_row
        for ident in ("10.1038/nature14539", "1706.03762v7", "10.1002/(SICI)1234"):
            self.assertEqual(row(1, dict(title=ident, info="v2")), f"1. `{ident}` · v2")
        title = row(1, dict(title="a`\n[link](https://example.org)\n2. b", info="v2"))
        self.assertEqual(title.count("`"), 2)
        self.assertEqual(len(title.splitlines()), 1)

    def test_help_does_not_submit_or_resume_anything(self):
        import copy
        s = self.state
        ui.experiment.create(s, "测试")
        before = copy.deepcopy(s)
        for q in ("阶段和接续怎么用？", "科研帮助", "科研功能怎么用"):
            help_text = ui.entry_guide(s, q, [])
            for word in ("保存研究进度", "查看研究进度", "同一工作区"):
                self.assertIn(word, help_text)
            self.assertEqual(s, before)
        for q in ("阶段", "接续", "讨论项目阶段和接续是什么", "接续研究", "恢复研究 1"):
            self.assertIsNone(ui.entry_guide(s, q, []))
        self.assertIsNone(ui.entry_guide(s, "阶段和接续怎么用", ["other"]))

    def test_usage_is_not_a_design_or_a_topic(self):
        from copy import deepcopy
        from package.plugins.research import composer
        s = self.state
        for mode in ("off", "evolve"):
            if mode == "evolve":
                ui.experiment.create(s, "改进现有方案")
            before = deepcopy(s)
            for skill, title in (("evolve-design","程序演进实验"), ("idea-tree-team","研究思路树"),
                                 ("literature-searcher","文献检索")):
                for suffix in ("怎么用？", "：怎么开始", "这个技能是啥呀", " help", "\u200b如何使用"):
                    self.assertEqual(composer.usage_chip(skill + suffix), skill)
                    for text in (suffix, skill + suffix, "/" + skill + suffix):
                        self.assertIn(title, ui.entry_guide(s, text, [skill]))
                        self.assertEqual(s, before)
            for text in ("Evolve：怎么用？", "研究树：是啥", "文献调研：使用说明"):
                self.assertIn("只显示说明", ui.entry_guide(s, text, []))
            for text in ("怎么用梯形法计算误差？", "怎么用？给出一个实验", "确认并启动的流程是什么", "优化误差"):
                self.assertIsNone(composer.usage_chip("evolve-design" + text))
                self.assertIsNone(ui.entry_guide(s, text, ["evolve-design"]))
            self.assertIsNone(ui.entry_guide(s, "怎么用？", ["custom"]))
            self.assertIsNone(ui.entry_guide(s, "怎么用？", ["evolve-design", "custom"]))
            self.assertEqual(s, before)

    def test_chip_acknowledgements_never_create_or_replace_pending_work(self):
        from copy import deepcopy
        from package.plugins.research import composer
        s=self.state
        for key in ("evolve-design", "idea-tree-team", "sd-evolve-design", "literature-searcher"):
            for reply in ("继续", "：确认", "确认并启动", "启动研究", "核对预算", " 好的。", "OK"):
                before=deepcopy(s)
                self.assertEqual(composer.usage_chip(key+reply), key)
                self.assertTrue(ui.entry_guide(s,key+reply,[key]))
                self.assertEqual(s,before)
        d=ui.experiment.create(s,"改写摘要")
        for step,label in enumerate(("确认，继续","核对预算","确认并启动"),1):
            d["step"]=step
            before=deepcopy(s)
            for query,skills in (("Evolve：继续",[]),("确认并启动",["evolve-design"]),
                                 ("evolve-design继续",["evolve-design"])):
                self.assertIn(label,ui.entry_guide(s,query,skills))
            self.assertNotIn(label,ui.entry_guide(s,"继续",["idea-tree-team"]))
            self.assertEqual(s,before)
        ui.update(s, "pick_off", None)
        before=deepcopy(s)
        self.assertNotIn("第 3 步",ui.entry_guide(s,"继续",["evolve-design"]))
        self.assertEqual(s,before)

    def test_explicit_unwrapped_commands_still_reach_the_workflow(self):
        from package.plugins.research import composer
        for action in ("确认并启动", "继续研究", "启动研究", "核对预算", "确认，继续"):
            self.assertIsNone(ui.entry_guide(self.state,action,[]))
        for detail in ("继续研究数值积分的误差", "继续改写摘要", "启动研究需要多少轮？"):
            self.assertIsNone(composer.usage_chip("idea-tree-team"+detail))
            self.assertIsNone(ui.entry_guide(self.state,detail,["idea-tree-team"]))
        self.assertIsNone(ui.entry_guide(self.state,"继续",["report-writer"]))
        self.assertIsNone(ui.entry_guide(self.state,"继续",["idea-tree-team","other"]))

    def test_old_controls_plain_language(self):
        for text in ("这些功能我都不知道咋用，那个阶段和接续根本不知道是啥，原来的SD里面有吗",
                     "「阶段」和「接续」这两个按钮，原版 SD 有吗？", "阶段、接续咋用？"):
            answer = ui.entry_guide(self.state, text, [])
            for word in ("原版 SD", "/idea", "/evolve-design", "恢复研究 1"):
                self.assertIn(word, answer)
        for text in ("阶段和接续", "阶段和接续风险有什么区别？", "分析项目的阶段和接续"):
            self.assertIsNone(ui.entry_guide(self.state, text, []))

    def test_report_sources_are_not_all_notes(self):
        version = dict(inputs=[dict(sourcefile=True), dict(id=4)])
        self.assertEqual(ui.source_summary(version), "1 份来源文件")
        version["sources"] = ["Note"]
        self.assertEqual(ui.source_summary(version), "1 条证据 · 1 份来源文件")
        self.assertEqual(ui.source_summary(dict(file="a", source_mime="text/plain")), "文件快照")

    def test_report_link_pins_the_actual_revision(self):
        s = self.state
        v = dict(id=2, stage="report", branch=0, sha="a"*64, text="见 [evidence1]", sources=["论文"])
        s.update(versions=[v], mode="report")
        key = "report_refs_2_" + v["sha"]
        card = ui.chat_card(s)
        self.assertIn(key, str(card))
        self.assertIn("报告与引用 v2", str(card))
        self.assertIn("cv_trace_2", str(card))
        self.assertFalse(ui.update(s, key+"x", None))
        self.assertTrue(ui.update(s, key, None))
        self.assertEqual((s["reader"], s["version"]), (2, 2))
        for bad in (dict(branch=1), dict(sha="b"*64), dict(file="note.md"),
                    dict(stage="analysis"), dict(sources=[])):
            s["versions"] = [dict(v, **bad)]
            self.assertFalse(ui.update(s, key, None))

    def test_saved_study_hint_matches_actions_on_upgrade(self):
        self.state.update(shelf=dict(items=[dict(title="A", token="a", info="v1")]),
                          carry_note="选择要接续的研究。")
        empty = str(ui.saved_studies(self.state))
        self.assertIn("恢复研究", empty)
        self.assertIn("不会自动运行", empty)
        self.assertNotIn("接续", empty)
        self.state["branches"][0]["name"] = "B"
        full = str(ui.saved_studies(self.state))
        self.assertIn("新建任务", full)
        self.assertNotIn("carry_load_", full)
        self.assertIn("保存进度", full)
        for q in ("恢复研究 1", "接续研究 1"):
            self.assertEqual(ui.continuity.parse(q), "load:1")
        self.assertIsNone(ui.continuity.parse("恢复研究 11"))
        self.state["carry_note"] = "保存失败"
        self.assertIn("保存失败", str(ui.saved_studies(self.state)))

    def test_scorecard_hash_is_labeled_separately_from_result(self):
        tool = dict(name="mcp_sdresearch_evolve_run", id="abc", sha="aaa")
        self.assertIn("作业编号 abc · 评分规则 aaa", ui.tool_trace_label(tool))
        self.assertEqual(ui.tool_trace_label(dict(name="read", sha="x")), "read · x")

    def test_resources_show_actual_expert_state_not_historical_import_counts(self):
        rows = [
            dict(id="sd-a", installed=True),
            dict(id="a", installed=False, displayName={"zh":"未安装的自定义专家"}),
            dict(id="sd-b", installed=True),
            dict(id="sd-other", installed=True),
        ]
        status = ui.setup_sd.expert_status(rows, ["sd-a", "sd-b", "sd-c"])
        self.assertEqual(status, dict(installed=1, pending=["未安装的自定义专家"], missing=["sd-c"]))
        self.state["page"] = "tools"
        no_data = str(ui.view(ui.PANEL, self.state))
        self.assertIn("暂时无法读取专家状态", no_data)
        self.assertNotIn("已安装 0 项", no_data)
        self.state["_expert_status"] = status
        detail = str(ui.view(ui.PANEL, self.state))
        self.assertIn("已安装 1 项，待安装 1 项", detail)
        self.assertIn("未安装的自定义专家", detail)
        self.assertIn("未找到 1 份模板", detail)

    def test_only_propose_workable_parallelism(self):
        from package.plugins.research import programs
        for rounds in range(1, 41):
            hint = programs.worker_hint(rounds, 1)
            if hint:
                workers = int(hint.split("并行 ")[1].split("」")[0])
                self.assertEqual(programs.parallelism(rounds, workers), workers)
        self.assertFalse(programs.worker_hint(4, 1))
        self.assertIn("并行 2", programs.worker_hint(8, 1))
        self.assertIn("并行 1", programs.worker_hint(8, 2))

    def test_graph_links_an_experiment_only_to_its_actual_node(self):
        self.state["branches"][0]["research"] = dict(id="tree", nodes=[
            dict(id="8", hypothesis="Long context", kind="candidate")])
        anchor = dict(tree="tree", node="8", hypothesis="Long context")
        self.state["design"] = dict(step=3, status="design", id="d", ix=0,
            link=anchor, objective="Long context · Measure error", draft="not for display")
        data = memory.snapshot(self.state)
        self.assertNotIn("not for display", str(data))
        self.assertEqual(data["design"]["objective"], "Measure error")
        link = ["htree-8", "draft-d", "关联实验"]
        self.assertIn(link, memory.project(data)["edges"])
        anchor["tree"] = "other"
        self.assertNotIn(link, memory.project(memory.snapshot(self.state))["edges"])
        self.state["design"]["status"] = "done"
        self.assertNotIn("draft-d", str(memory.project(memory.snapshot(self.state))))

    def test_program_tie_relabels_restored_results_without_mutating_evidence(self):
        import copy
        from package.plugins.research import experiment
        saved = "复评分最高为 #1。 已评测 2 个新候选"
        d = dict(id="d", kind="program", objective="measure", status="done", step=4,
                 algorithm="openevolve", rounds=2, local=True, result=saved,
                 job=dict(id="j", method="open", version=5, objective="measure",
                          metric="mae", direction="minimize", winner=1, nodes=[
                              dict(index=0, score=0.69, probeValue=3.03, text="a=0"),
                              dict(index=1, score=1.0, gateValue=2.58e-16, text="a=1"),
                              dict(index=2, score=1.0, gateValue=2.55e-16, text="a=2")]))
        before = copy.deepcopy(d)
        result = experiment.summary(d)
        self.assertEqual(result["tiedTopIndices"], [1, 2])
        self.assertEqual(result["selectedIndex"], 1)
        text = experiment.describe(d)
        self.assertEqual(result["result"], text)
        self.assertIn("并列第一，选用#1", text)
        self.assertIn("原始指标有差异", text)
        self.assertNotIn("最高为", text)
        self.assertIn("并列第一", str(ui.experiment_history_row(d["job"])))
        self.assertEqual(d, before)
        d["job"]["nodes"][2].update(text='"header"\na=1', gateValue=2.58e-16)
        text = experiment.describe(d)
        self.assertNotIn("原始指标有差异", text)
        self.assertIn("1 份正文重复", text)
        self.assertEqual(experiment.program_result(text, d["job"]), text)

    def test_ties_require_exact_leading_scores_and_a_selected_leader(self):
        from package.plugins.research import experiment
        job = dict(metric="mae", direction="minimize", winner=1, nodes=[
            dict(index=0, score=0.1), dict(index=1, score=1.0),
            dict(index=2, score=0.9999999999999999)])
        self.assertFalse(experiment.tie_note(job))
        job["nodes"][2]["score"] = 1.0
        self.assertFalse(experiment.tie_note(dict(job, winner=0)))
        self.assertFalse(experiment.tie_note(dict(job, winner=None)))
        self.assertFalse(experiment.tie_note(dict(job, holdout={})))
        job["nodes"][0]["score"] = 1.0
        job["winner"] = 0
        self.assertIn("选用基线", experiment.tie_note(job))
        del job["nodes"][1]["score"]
        self.assertFalse(experiment.tie_note(job))

    def test_replay_distinguishes_attempts_from_repeated_program_bodies(self):
        from package.plugins.research import lab, search_service
        def program(i, code):
            return dict(index=i, text=code, parent=0 if i else None, score=1.)
        source = "def f(): return 1"
        nodes = [program(0, source), program(1, '"intro"\n\n' + source),
                 program(2, 'def f(): return 2'), program(3, "def f(): return 2"),
                 program(4, "def f(): return 'x'"), program(5, "def f(): return 'y'")]
        job = dict(index=0, id="r", winner=0, objective="H · Compute error",
                   link=dict(number=7, hypothesis="H"), version=3, method="puct",
                   metric="mae", direction="minimize", nodes=nodes)
        self.assertEqual(lab.repeated_programs(job), {1:0, 3:2})
        self.assertEqual(lab.repeated_programs(dict(job, holdout={})), {})
        run = search_service.replay(dict(method="puct", judged=[job]))
        self.assertEqual(run["displayGoal"], "Compute error")
        self.assertEqual(run["sourceNode"], 7)
        self.assertEqual(run["items"][1]["repeatOf"], 0)
        self.assertEqual(len(run["items"]), len(nodes))
        self.assertNotIn("repeatOf", nodes[1])
        self.assertEqual(nodes[1]["text"], '"intro"\n\n' + source)
        self.assertIn("v3 · PUCT · 节点 7", str(ui.experiment_history_row(job)))

    def test_experiment_graph_describes_real_test_only(self):
        job = dict(id="r", method="open", objective="H · Predict", nodes=[], metric="mae",
                   link=dict(tree="r",node="4",number=5,hypothesis="H"))
        version = dict(id=1, branch=0, path=["root"], text="Test", time="now", sha="hash",
                       sources=[], judgment=job)
        self.state["versions"]=[version]
        def output():
            return next(n for n in memory.project(memory.snapshot(self.state))["nodes"] if n["key"]=="v1")
        self.assertNotIn("measurement", output())
        job["test"]=[2,1]
        node=output()
        self.assertEqual(node["experiment"],"OpenEvolve · 节点 5")
        self.assertEqual(node["goal"],"Predict")
        self.assertIn("2 → 1",node["measurement"])

    def test_graph_run_is_bound_to_frozen_files_and_matching_receipt(self):
        def result(i, provider):
            job = dict(id=str(i), method="puct", provider=provider, scorecard="hash",
                       files={"cars.csv": str(i)*64, "unknown": None}, winner=0, metric="mae",
                       nodes=[dict(index=0, sha="a"*64, score=0.5, gateValue=1.0)])
            tool = dict(name="mcp_sdresearch_evolve_run", id=str(i), sha="hash")
            return dict(id=i, branch=0, path=["root"], text="x", time="now", sha="hash",
                        sources=[], tools=[tool], judgment=job, model="项目候选" if i==1 else "model-A")
        versions = [result(1,"project"),result(2,"model")]
        self.state["versions"]=versions
        g=memory.project(memory.snapshot(self.state))
        self.assertEqual([n["title"] for n in g["nodes"] if n["kind"]=="模型"], ["model-A"])
        self.assertIn(["run-2","mmodel-A","模型"],g["edges"])
        inputs=[n for n in g["nodes"] if n["kind"]=="输入文件"]
        self.assertEqual(len(inputs),2)
        for i,node in enumerate(inputs,1):
            self.assertIn(str(i)*64,node["detail"])
            self.assertIn([node["key"],"run-"+str(i),"登记输入"],g["edges"])
            self.assertIn(["run-"+str(i),"v"+str(i),"生成"],g["edges"])
        self.assertIn("基线 · mae 1",str(g["nodes"]))
        versions[0]["tools"][0]["sha"]="different"
        versions[1]["tools"][0]["id"]="wrong-run"
        self.assertNotIn("登记输入",str(memory.project(self.state)))

    def test_graph_local_codec_uses_sample_digest_without_model(self):
        job=dict(id="c",method="open",provider="local",sample="text.txt",holdout={},
                 probe=dict(sha="a"*64),nodes=[],scorecard="hash",calls=0)
        self.state["versions"]=[dict(id=1,branch=0,path=["root"],text="x",time="now",
            sha="hash",sources=[],judgment=job,model="本地参数搜索",
            tools=[dict(name="mcp_sdresearch_evolve_run",id="c",sha="hash")])]
        g=memory.project(self.state)
        self.assertFalse(any(n["kind"]=="模型" for n in g["nodes"]))
        self.assertTrue(any(n["title"]=="text.txt" and "a"*64 in n["detail"] for n in g["nodes"]))

    def test_idle_slot_stays_empty_even_for_a_legacy_picker(self):
        for picker in (None, "choose", "phases", "carry"):
            self.state["picker"] = picker
            self.assertFalse(ui.composer_controls(self.state).children)
        self.state.pop("picker")
        panel = str(ui.view(ui.PANEL, self.state))
        for name in ("程序演进实验", "研究思路树", "已保存的研究"):
            self.assertIn(name, panel)

    def test_all_modes_have_valid_native_controls_before_first_task(self):
        for mode in ui.MODES:
            ui.update(self.state, "pick_" + mode, None)
            for picker in (None, "carry"):
                self.state["picker"] = picker
                for slot in (ui.BAR, ui.PANEL):
                    with self.subTest(mode=mode, picker=picker, slot=slot):
                        self.assertTrue(validate_root(ui.view(slot, self.state)).ok)

    def test_graph_includes_unpublished_work_and_omits_draft_code(self):
        b = self.state["branches"][0]
        b["papers"] = {"rows": [dict(identifier="42", title="Paper", url="https://example.org")]}
        b["research"] = dict(id="r", nodes=[
            dict(id="top", hypothesis="A", kind="direction"),
            dict(id="child", hypothesis="B", parentId="top"),
        ])
        self.state["design"] = dict(id="d", objective="Test", ix=0, step=1,
                                    status="design", draft="private code")
        data = memory.snapshot(self.state)
        self.assertNotIn("private code", str(data))
        g = memory.project(data)
        self.assertIn(["hr-top", "hr-child", "展开"], g["edges"])
        self.assertIn(["b0", "draft-d", "实验设计"], g["edges"])
        self.assertEqual(len([x for x in g["edges"] if x[-1] == "检索到"]), 1)
        self.state["design"]["status"] = "done"
        self.assertNotIn("draft-d", str(memory.project(memory.snapshot(self.state))))

    def test_flattened_skill_prefix_can_only_request_a_design(self):
        from package.plugins.research import composer, experiment
        for message in ("idea-tree-team是什么？", "idea-tree-team", "evolve-design --no-confirm",
                        "evolve-design：--no-confirm 改写内容", "提及evolve-design改写文本",
                        "evolve-design怎么用", "evolve-design确认并启动"):
            self.assertIsNone(composer.flattened_entry(message, self.state))
        for message in ("evolve-design改写摘要|原稿", "evolve-design：优化计算步骤"):
            name = composer.flattened_entry(message, self.state)
            self.assertEqual(name, "evolve-design")
            self.assertEqual(experiment.command(message, [name])[1], {})
        self.assertEqual(composer.flattened_entry("idea-tree-team比较两种方法", self.state),
                         "idea-tree-team")
        self.state["design"] = {"status": "design", "step": 2}
        self.assertIsNone(composer.flattened_entry("evolve-design改写摘要", self.state))

    def test_saved_papers_visible_in_restored_branch_without_fresh_search(self):
        from package.plugins.research import conversation
        s=self.state
        s.update(mode="literature",page="papers")
        paper=dict(title="Original title",year="2020",identifier="10.1234/a",
                   authors=["A","B","C","D"],source="crossref",url="https://doi.org/10.1234/a")
        branch=s["branches"][0]
        branch["papers"]=dict(query=paper["identifier"],source="doi",rows=[paper])
        conversation.save_paper(s,0)
        self.assertFalse(ui.saved_references(s,[paper]))
        branch.pop("papers")
        view=ui.view(ui.PANEL,s)
        self.assertTrue(validate_root(view).ok)
        for word in ("已保存文献","Original title","C 等","打开来源"):
            self.assertIn(word,str(view))
        self.assertNotIn("当前没有检索记录",str(view))
        self.assertNotIn("记为证据",str(view))
        branch["notes"].clear()
        self.assertNotIn("Original title",str(ui.view(ui.PANEL,s)))

    def test_reader_start_supports_old_checkpoints_and_disabled_graph(self):
        self.state["branches"][0]["notes"] = ["private evidence"]
        for disabled in (True,False):
            view=ui.reader_start(self.state,disabled)
            self.assertTrue(validate_root(view).ok)
            self.assertNotIn("查看会话图谱",str(view))
            self.assertNotIn("图谱",str(view))
            self.assertIn("打开本地文件",str(view))
            self.assertIn("1 条证据",str(view))
            self.assertNotIn("private evidence",str(view))


    def test_version_trace_uses_test_not_gate_and_keeps_full_precision(self):
        job = dict(test=[6.081162790697674, 2.9610044294644617], method="open", metric="mae",
                   direction="minimize", winner=4, objective="predict", rubric="error",
                   calls=0, provider="project", files={"input.csv":"file-hash"},scorecard="card-hash",
                   nodes=[dict(index=4, gateValue=3.4518082125813256, score=0.2246, sha="source-hash")])
        compact = str(ui.judgment_trace(job, False))
        for label in ("OpenEvolve","优选 #4","6.08116","2.961","模型调用 0 次"):
            self.assertIn(label,compact)
        self.assertNotIn("3.4518",compact)
        self.assertNotIn("file-hash",compact)
        expanded=str(ui.judgment_trace(job,True))
        for label in ("3.4518","2.9610044294644617","source-hash","file-hash","card-hash"):
            self.assertIn(label,expanded)
        self.state.update(versions=[dict(id=5),dict(id=7)],detail="trace")
        self.assertTrue(ui.update(self.state,"trace_values",None))
        self.assertEqual(self.state["trace_values"],7)
        ui.update(self.state,"version","5")
        self.assertNotIn("trace_values",self.state)

    def test_trace_separates_goal_from_contract_and_job_from_design(self):
        v = dict(turn="evolve-" + "a"*32)
        job = dict(method="puct", objective="my goal\nlong contract", id="b"*32,
                   winner=0, nodes=[], rubric="r", scorecard="c")
        compact = str(ui.judgment_trace(job, False, v))
        for word in ("my goal", "实验编号 " + "a"*32, "作业编号 " + "b"*32):
            self.assertIn(word, compact)
        self.assertNotIn("long contract", compact)
        self.assertIn("long contract", str(ui.judgment_trace(job, True, v)))
        self.assertNotIn("实验编号", str(ui.judgment_trace(job, False, dict(turn="import"))))

    def test_version_trace_without_independent_test_has_no_test_verdict(self):
        job=dict(method="puct", objective="x", winner=0, nodes=[], rubric="r", scorecard="c")
        blind=str(ui.judgment_trace(job,False))
        self.assertIn("模型盲评",blind)
        self.assertNotIn("独立测试",blind)
        job.update(test=[],testGate={"mode":"suite"},gateCheck=[0.25,0.25])
        panel=str(ui.judgment_trace(job,False))
        self.assertIn("无留出",panel)
        self.assertIn("保留基线",panel)
        self.assertNotIn("独立测试",panel)

    def test_graph_setting_is_account_scoped_and_not_in_saved_studies(self):
        from package.plugins.research import continuity
        ctx = SimpleNamespace(metadata={"user_id": "a"}, session_id="one")
        ops = SimpleNamespace(session_context=ctx)
        pref = ui.graph_setting(ops)
        self.assertEqual(pref.scope, "application")
        ctx.session_id = "two"
        self.assertEqual(pref.key, ui.graph_setting(ops).key)
        ctx.metadata["user_id"] = "b"
        self.assertNotEqual(pref.key, ui.graph_setting(ops).key)
        self.assertNotIn("_graph_off", continuity.KEEP)

    def test_graph_setting_hides_check_when_off(self):
        self.state.update(page="tools", _graph_result=ui.text("probe verdict"))
        for disabled in (True, False):
            self.state["_graph_off"] = disabled
            panel = ui.view(ui.PANEL, self.state)
            self.assertTrue(validate_root(panel).ok)
            self.assertEqual("probe verdict" in str(panel), not disabled)
            self.assertEqual("graph_enable" in str(panel), disabled)
            self.assertEqual("graph_probe" in str(panel), not disabled)

    def test_registered_topic_has_one_compact_launch_row_and_accurate_board(self):
        from package.plugins.research import conversation
        s = self.state
        conversation.prepare(s, "研究树：日影与太阳高度有何关系？请只登记课题。", [])
        bar = ui.composer_controls(s)
        panel = ui.view(ui.PANEL, s)
        self.assertTrue(validate_root(bar).ok and validate_root(panel).ok)
        self.assertNotIn("日影", str(bar))
        self.assertIn("it_once_" + ui.study_token(s), str(bar))
        self.assertIn("待启动", str(panel))
        self.assertNotIn("选择技能", str(panel))
        self.assertIn("日影", str(panel))
        ui.update(s, "pick_off", None)
        self.assertFalse(ui.composer_controls(s).children)
        self.assertNotIn("待启动", str(ui.view(ui.PANEL, s)))

    def test_tree_sources_use_frozen_citations_only(self):
        from package.plugins.research import ideas, conversation
        s = self.state
        b = s["branches"][0]
        paper = dict(identifier="10.1234/saved", url="https://doi.org/10.1234/saved",
                     title="Saved record", source="crossref")
        b['papers'] = dict(rows=[paper])
        conversation.save_paper(s, 0)
        conversation.prepare(s, "研究树：问题？请只登记课题。", [])
        r = b["research"] = ideas.start(ideas.plan(s), "test")
        b["notes"].clear()
        b["papers"] = dict(rows=[dict(paper, identifier="2", title="Later record")])
        graph = memory.project(memory.snapshot(s))
        record = next(n for n in graph["nodes"] if n["title"]=="Saved record")
        self.assertEqual([x for x in graph["edges"] if x[-1]=="研究材料"],
                         [[record["key"], "h"+r["id"]+"-ROOT", "研究材料"]])
        for unavailable in ("", "not json", "[]", '{"citations":null}'):
            r["materials"] = unavailable
            self.assertNotIn("研究材料", str(memory.project(memory.snapshot(s))))

    def test_early_stop_distinguishes_completed_rounds_from_requested_rounds(self):
        from package.plugins.research import ideas
        r = dict(status="completed", reason="No new legal candidate fits the remaining tree limits",
                 round=1, settings={"maxRounds":2}, version=2)
        self.assertIn("节点数", ideas.early_stop(r))
        self.assertIn("v2", ideas.early_stop(r))
        for status in ("paused", "ended", "interrupted"):
            self.assertFalse(ideas.early_stop(dict(r, status=status)))
        self.assertFalse(ideas.early_stop(dict(r, round=2)))
        self.assertNotIn("private", ideas.early_stop(dict(r, reason="private model text")))
