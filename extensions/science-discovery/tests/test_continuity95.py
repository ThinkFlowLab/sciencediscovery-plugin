import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock
from package.plugins.research import (
    continuity as c,
    lab,
    memory,
    conversation,
    experiment,
)
from package.plugins.research.extension import permitted


def empty():
    return dict(mode="off", active=0, branches=[dict(name="主问题", notes=[])])


def report():
    s = empty()
    s.update(
        mode="report",
        mcp="mcp_test",
        pending=dict(kind="review"),
        file_context=dict(excerpt="private-data"),
        chat_request="origin",
    )
    s["branches"][0].update(name="研究温度", notes=["10.1/test · 夏季观测"])
    s["branches"][0]["citations"] = {
        "10.1/test · 夏季观测": dict(
            title="夏季观测", identifier="10.1/test", url="https://doi.org/10.1/test"
        )
    }
    lab.save(s, "t1", "夏季需要分区观测。")
    return s


class Transfers(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ctx = SimpleNamespace(session_id="a", metadata={"user_id": "u"})
        self.meta = dict(
            session_id="a",
            user_id="u",
            mode="agent.code.normal",
            work_mode="code",
            project_dir="/data/x",
            project_id="a",
            channel_id="web",
        )

    def test_domain(self):
        a = c.domain(self.meta, self.ctx)
        self.assertNotEqual(a, c.domain(dict(self.meta, project_id="b"), self.ctx))
        self.assertNotEqual(
            a, c.domain(dict(self.meta, project_dir="/data/y"), self.ctx)
        )
        self.assertNotEqual(a, c.domain(dict(self.meta, work_mode="work"), self.ctx))
        for kw in (
            dict(user_id="v"),
            dict(session_id="other"),
            dict(channel_id="foreign"),
            dict(project_dir=""),
            dict(team_name="team"),
        ):
            with self.assertRaises(ValueError):
                c.domain(dict(self.meta, **kw), self.ctx)

    def test_resume_after_exit_keeps_chat_inactive(self):
        for with_version in (True, False):
            src = report()
            src["mode"] = "off"
            if not with_version:
                src.pop("versions")
            dest = empty()
            c.resume(dest, c.snapshot(src, "a"))
            self.assertEqual(dest["mode"], "off")
            self.assertEqual(dest["page"], "versions" if with_version else "tree")

    def test_redaction(self):
        item = c.snapshot(report(), "a")
        s = empty()
        c.resume(s, item)
        for key in ["file_context", "pending", "chat_request", "mcp"]:
            self.assertNotIn(key, s)
        self.assertNotIn("mcp", s["versions"][0])
        self.assertEqual(s["versions"][0]["origin"]["sha"], item["sha"])
        with self.assertRaises(LookupError):
            c.resume(s, item)
        item["data"]["seq"] = 900
        with self.assertRaises(LookupError):
            c.resume(empty(), item)

    def test_sensitive(self):
        s = report()
        s["branches"][0]["notes"].append("sk-" + "a" * 32)
        with self.assertRaises(LookupError):
            c.snapshot(s, "a")
        with (
            patch.object(c, "forbidden", return_value=True),
            self.assertRaises(LookupError),
        ):
            c.snapshot(report(), "a")

    def test_no_running_grant(self):
        s = report()
        d = experiment.create(s, "优化压缩算法", dict(auto=True))
        d.update(step=3, model="x", input="project.txt", launch=True)
        other = empty()
        c.resume(other, c.snapshot(s, "a"))
        restored = other["design"]
        self.assertNotEqual(d["id"], restored["id"])
        self.assertFalse(restored["auto"])
        self.assertNotIn("launch", restored)
        self.assertEqual(restored["step"], 1)
        d["status"] = "running"
        with self.assertRaises(LookupError):
            c.snapshot(s, "a")

    def test_claim_reference(self):
        s = report()
        self.assertIn("没有", conversation.local(s, "标注依据 v1 证据 1：并不存在"))
        self.assertIn("没有", conversation.local(s, "标注依据 v1 证据 2：分区观测"))
        self.assertIn("已关联", conversation.local(s, "标注依据 v1 证据 1：分区观测"))
        self.assertIn("已存在", conversation.local(s, "标注依据 v1 证据 1：分区观测"))
        conversation.local(s, "撤回证据")
        other = empty()
        c.resume(other, c.snapshot(s, "a"))
        rels = [r[-1] for r in memory.project(other)["edges"]]
        for edge in ("接续成果", "依据标注", "出自", "题录来源"):
            self.assertIn(edge, rels)
        self.assertIn("已撤回", conversation.local(other, "撤回标注 v1 1"))
        self.assertTrue(s["versions"][0]["claims"])

    async def test_disabled_no_read(self):
        state = SimpleNamespace(get=AsyncMock(), set=AsyncMock())
        ops = SimpleNamespace(session_context=self.ctx, state=state)
        with patch.object(c, "host", AsyncMock(return_value=("ref", False, False))):
            for cmd in ("save", "list", "load:1"):
                self.assertIn("关闭", await c.perform(ops, report(), cmd))
        state.get.assert_not_awaited()
        state.set.assert_not_awaited()

    async def test_replace_and_forget(self):
        stored = SimpleNamespace(exists=False, version=0, value=None)

        async def put(ref, value, expected_version):
            self.assertEqual(expected_version, stored.version)
            stored.value = copy.deepcopy(value)
            stored.version += 1
            stored.exists = True
            return SimpleNamespace(is_set=True)

        ops = SimpleNamespace(
            session_context=self.ctx,
            state=SimpleNamespace(set=put, get=AsyncMock(return_value=stored)),
        )
        with patch.object(c, "host", AsyncMock(return_value=("ref", True, False))):
            for _ in range(2):
                self.assertIn("已保存", await c.perform(ops, report(), "save"))
            self.assertEqual(len(stored.value), 1)
            self.assertIn("已忘记", await c.perform(ops, empty(), "drop:1"))
            self.assertEqual(stored.value, [])
            self.assertIn("没有", await c.perform(ops, empty(), "load:1"))

    def test_recall_read_only(self):
        for name in [
            "memory_search",
            "memory_get",
            "write_memory",
            "edit_memory",
            "memory_delete",
        ]:
            tool = SimpleNamespace(tool_name=name, tool_call_id="id")
            self.assertFalse(permitted(tool, {}))
            self.assertEqual(
                permitted(tool, {}, c.READ_TOOLS),
                name in ("memory_search", "memory_get"),
            )

    async def test_project_sample(self):
        session = SimpleNamespace(
            read_file=AsyncMock(
                return_value={"status": "ok", "file": {"content": "hi" * 2200}}
            )
        )
        ops = SimpleNamespace(session=session)
        self.assertEqual(len(await experiment.samples(ops, {"input": "sample.txt"})), 8)
        with self.assertRaises(ValueError):
            await experiment.samples(ops, {"input": "../sample.txt"})
        session.read_file.assert_awaited_once()


class StudyGraph(unittest.TestCase):
    def test_title_preserves_custom_name_and_uses_first_real_search(self):
        state=report()
        v=state["versions"][0]
        v["literature"]=dict(query="climate",rows=[dict(title="topic")])
        self.assertEqual(c.study_title(state),"研究温度")
        state["branches"][0].update(name="主问题",paper_request="old")
        lab.save(state,"next","记录完毕")
        item=c.snapshot(state,"test")
        self.assertEqual(item["title"],"climate")
        self.assertNotIn("paper_request",item["data"]["branches"][0])
        item["title"]="记录完毕"
        self.assertEqual(c.describe(item)["title"],"climate")
        self.assertIn("1 条证据",c.describe(item)["info"])

    def test_graph_avoids_duplicate_edges_and_preserves_distinct_sources(self):
        state=report()
        v=state["versions"][0]
        paper=dict(identifier="1",title="title",source="a",url="https://a.org/1",doi="10.9876/test")
        v["literature"]=dict(rows=[paper,dict(paper),dict(paper,source="b",url="https://b.org/1",doi="")])
        g=memory.project(state)
        self.assertEqual(len([e for e in g["edges"] if e[-1]=="检索到"]),2)
        self.assertTrue(any("10.9876/test" in node["detail"] for node in g["nodes"]))
