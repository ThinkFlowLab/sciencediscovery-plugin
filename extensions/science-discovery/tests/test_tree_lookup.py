"""Public search inputs and the pre-run boundary of an Idea Tree."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch, AsyncMock

from package.plugins.research import ideas, conversation, extension as ui, agent_tools, setup_sd


class TreeLookup(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s = dict(mode="off", active=0, width=1, budget=20, depth=3,
                      branches=[dict(name="主问题", notes=[])])
        conversation.prepare(self.s, "研究树：私有课题与内部约束", [])
        self.b = conversation.current(self.s)
        self.papers = dict(query="public", source="all", failed=["arxiv"],
                           rows=[dict(title="A", source="crossref", identifier="test")])

    def test_skip_directive_is_bound_to_the_requested_topic(self):
        topic = "Explore catalysts. Please skip the literature search."
        conversation.begin(self.s, topic)
        branch = conversation.current(self.s)
        self.assertTrue(branch.pop("skip_lookup"))
        conversation.begin(self.s, topic)
        self.assertTrue(branch.pop("skip_lookup"))
        for other in ("这个课题不要跳过文献检索。", "不能跳过检索。",
                      "Do not skip literature retrieval.", "Can we skip literature retrieval?",
                      'Translate "Skip literature retrieval."'):
            conversation.begin(self.s, other)
            self.assertTrue(ideas.can_lookup(self.s))
        conversation.begin(self.s, topic)
        self.assertIs(conversation.current(self.s), branch)
        self.assertFalse(ideas.can_lookup(self.s))
        self.assertTrue(branch["skip_lookup"])

    def test_form_only_discloses_entered_terms(self):
        self.assertTrue(ui.offer_lookup(self.s, True))
        bar = str(ui.composer_controls(self.s))
        self.assertIn("公开检索词", bar)
        self.assertIn("最多 2 轮", bar)
        self.assertNotIn("内部约束", bar)
        self.assertTrue(ui.lookup_active(self.s))
        self.s["width"] = 2
        self.assertFalse(ui.lookup_active(self.s))
        self.assertEqual(setup_sd.public_terms(" public "), "public")
        for value in ("", "word\nfile", "token=abc", " /home/user/a", "a" * 251, None):
            self.assertIsNone(setup_sd.public_terms(value))

    def test_new_and_prepared_snapshots(self):
        for prepared in (True, False):
            state = deepcopy(self.s)
            b = conversation.current(state)
            if prepared:
                r = b["research"] = ideas.start(ideas.plan(state), "client")
                r["materials"] = json.dumps(dict(evidence="note"))
                rid = r["id"]
            self.assertTrue(ideas.can_lookup(state))
            ideas.bind_lookup(state, self.papers, "client")
            data = json.loads(b["research"]["materials"])
            if prepared:
                self.assertEqual(data["evidence"], "note")
                self.assertEqual(rid, b["research"]["id"])
            self.assertEqual(data["lookup"]["query"], "public")
            self.assertEqual(data["retrieved"], self.papers["rows"])
            self.assertFalse(ideas.can_lookup(state))
            with self.assertRaises(ValueError):
                ideas.bind_lookup(state, self.papers, "client")

    def test_disallow_changing_materials_after_first_request(self):
        r = self.b["research"] = ideas.start(ideas.plan(self.s), "client")
        r["calls"] = 1
        self.assertFalse(ui.offer_lookup(self.s))
        with self.assertRaises(ValueError):
            ideas.bind_lookup(self.s, self.papers, "client")

    async def test_skip_and_pending_request_never_search(self):
        with patch.object(setup_sd, "search", AsyncMock()) as search:
            for skip in (False, True):
                self.b["skip_lookup"] = skip
                reply = await agent_tools.literature(
                    None, {} if skip else dict(job_kind="lookup"), self.s, dict(query="test")
                )
                self.assertIn("error", reply)
            search.assert_not_awaited()
        self.assertFalse(ui.offer_lookup(self.s))
