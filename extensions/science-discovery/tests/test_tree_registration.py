"""Regression for launch instructions leaking into the Idea Tree rubric."""
import unittest
from copy import deepcopy
from package.plugins.research import ideas, conversation


class Registration(unittest.TestCase):
    def setUp(self):
        self.state = dict(mode="off", active=0, width=1, budget=20, depth=3,
                          branches=[dict(name="主问题", notes=[])])

    def send(self, message):
        return conversation.prepare(self.state, message, [])

    def test_slash_settings_do_not_register_a_topic(self):
        for prefix in ("/idea-tree ", "/idea-tree-team ", "研究树："):
            self.setUp()
            reply, kind = self.send(prefix + "研究参数：水处理材料 快速")
            self.assertEqual(kind, "local")
            self.assertIn("已设置", reply)
            self.assertEqual(self.state["mode"], "tree")
            self.assertIsNone(ideas.plan(self.state))
            self.assertEqual(self.send(prefix + "研究参数：无效值")[1], "local")
            self.assertIsNone(ideas.plan(self.state))
            self.send(prefix + "比较材料的回收成本")
            study = ideas.start(ideas.plan(self.state), "test")
            self.assertEqual(study["settings"]["templateId"], "water-treatment-materials/v1")
            self.assertEqual(study["settings"]["explorationIntensity"], "quick")
            self.assertNotIn("研究参数", study["materials"])

    def test_wait_stays_local(self):
        objective = "如何比较带限函数的导数误差？只研究无噪声的数值微分权重。不联网。"
        reply, kind = self.send("研究树：" + objective + "请只登记课题，回复已登记，等待我点击启动。不调用工具。")
        self.assertEqual(kind, "local")
        self.assertIn("已登记", reply)
        self.assertIsInstance(reply, conversation.Registration)
        self.assertFalse(ideas.can_lookup(self.state))
        self.assertNotIn("research", conversation.current(self.state))
        record = ideas.start(ideas.plan(self.state), "test")
        self.assertEqual(record["objective"], objective)
        self.assertEqual(record["nodes"][0]["hypothesis"], objective)
        self.assertFalse(any(x in record["materials"] for x in ("等待", "登记", "调用工具")))
        self.assertEqual(self.send("启动研究")[1], "once")

    def test_reuse_unchanged(self):
        self.send("/idea-tree 先验概率如何确定？\n仅登记课题。")
        b = conversation.current(self.state)
        b["research"] = ideas.start(ideas.plan(self.state), "test")
        before = deepcopy(self.state)
        msg, kind = self.send("新课题：先验概率如何确定？请只登记课题。")
        self.assertIn("原研究", msg)
        self.assertEqual(kind, "local")
        self.assertEqual(self.state, before)
        self.send("新课题：请只登记课题。\n比较均值。")
        self.assertEqual(len(self.state["branches"]), 2)
        self.assertEqual(self.state["branches"][0], before["branches"][0])
        self.assertEqual(ideas.plan(self.state)["objective"], "比较均值。")

    def test_quoted_and_scientific_content(self):
        for topic in ["只登记课题会改变评分吗？", "实验仅登记课题组的响应时间。",
                      "比较「请只登记课题，回复已登记」和其他指令。", "只登记课题，测量时间。"]:
            reply, kind = self.send("/idea-tree-team " + topic)
            self.assertIsNone(kind)
            self.assertNotIsInstance(reply, conversation.Registration)
            self.assertEqual(ideas.plan(self.state)["objective"], topic)

    def test_missing_and_long(self):
        for q in ["只登记课题。", "长"*2001 + "。请只登记课题。"]:
            reply, kind = self.send("研究树：" + q)
            self.assertEqual(kind, "local")
            self.assertIn("尚未登记", reply)
            self.assertIsNone(ideas.plan(self.state))

    def test_consent_not_taken_from_other_request(self):
        self.state["mode"] = "tree"
        self.assertEqual(self.send("实验目标。请只登记课题。")[1], "local")
        self.assertEqual(self.send("请只登记课题。")[1], None)
        self.assertEqual(ideas.plan(self.state)["objective"], "实验目标。")

    def test_title_not_identity(self):
        short = "甲"*60
        self.send("研究树：" + short + "乙")
        self.send("研究树：" + short + "。请只登记课题。")
        self.assertEqual(self.state["active"], 1)
        self.send("研究树：" + short + "\n只登记课题")
        self.assertEqual(ideas.plan(self.state)["objective"], short)


class TreeSettings(unittest.TestCase):
    def setUp(self):
        self.state = dict(mode="tree", active=0, width=2, budget=100, depth=5,
                          branches=[dict(name="主问题", notes=[])])

    def test_desktop_limits_and_no_model(self):
        for count in (2, 120, 10000):
            msg, kind = conversation.prepare(
                self.state, f"研究参数：快速 最小化 最大深度 4 最大节点数 {count}", [])
            self.assertEqual(kind, "local")
            self.assertIn(f"最多 {count} 个节点", msg)
            self.assertIsNone(ideas.plan(self.state))
            settings = ideas.effective_settings(ideas.config(self.state))
            self.assertEqual((settings["maxDepth"], settings["maxNodes"], settings["scoreDirection"],
                              settings["explorationIntensity"]), (4, count, "minimize", "quick"))

    def test_atomic_and_questions(self):
        original = deepcopy(self.state)
        for q in ("标准 深度 4 节点 10001", "深入 深度 3.5", "节点 1", "最大化 最小化", "快速 节点 -1"):
            self.assertIn("未修改", conversation.prepare(self.state, "研究参数：" + q, [])[0])
        for q in ("参数估计能快速收敛吗？", "探索强度越高越好吗？", "深度 2 的误差如何评估？"):
            self.assertIsNone(conversation.params(self.state, q))
        self.state["idea_live"] = {"message":"启动中"}
        self.assertIn("冻结", conversation.prepare(self.state, "研究参数：快速", [])[0])
        self.state.pop("idea_live")
        self.assertEqual(self.state, original)

    def test_menu_and_manual_branch_limit(self):
        from package.plugins.research import extension, lab
        self.assertTrue(extension.update(self.state, "it_budget", "10000"))
        self.assertFalse(extension.update(self.state, "it_budget", "10001"))
        self.state["branches"].extend(dict(name=str(i), notes=[], parent=0) for i in range(99))
        lab.fork(self.state, "other")
        self.assertEqual(len(self.state["branches"]), 100)
        self.assertEqual(self.state["budget"], 10000)
