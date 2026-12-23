"""Web search delegates to the host tools; plugin only allows and prompts them."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import extension, prompt_sd


class WebSearchHostTools(unittest.TestCase):
    def test_allowed_includes_host_search_and_fetch_but_not_paid_search(self):
        for name in ("web_search", "web_fetch", "free_search",
                     "fetch_webpage", "mcp_free_search", "mcp_fetch_webpage"):
            with self.subTest(name=name):
                self.assertIn(name, extension.ALLOWED)
        for name in ("paid_search", "mcp_paid_search"):
            with self.subTest(name=name):
                self.assertNotIn(name, extension.ALLOWED)

    def test_permitted_accepts_host_free_search_and_fetch(self):
        state = dict(active=0)
        for name in ("free_search", "fetch_webpage", "mcp_free_search", "mcp_fetch_webpage"):
            call = NS(tool_name=name, arguments="{}", tool_call_id="1")
            with self.subTest(name=name):
                self.assertTrue(extension.permitted(call, state))
        call = NS(tool_name="paid_search", arguments="{}", tool_call_id="1")
        self.assertFalse(extension.permitted(call, state))

    def test_workspace_prompt_uses_actual_host_tool_names(self):
        for search, fetch in [("free_search", "fetch_webpage"),
                              ("mcp_free_search", "mcp_fetch_webpage"),
                              ("web_search", "web_fetch")]:
            with self.subTest(search=search, fetch=fetch):
                text = prompt_sd.workspace([search, fetch])
                self.assertIn(search, text)
                self.assertIn(fetch, text)
                if search != "web_search":
                    self.assertNotIn("web_search", text)
                if fetch != "web_fetch":
                    self.assertNotIn("web_fetch", text)

    def test_workspace_prompt_states_search_unavailable_when_no_tools(self):
        for tools in ([], ["read_file"], ["web_search"]):
            with self.subTest(tools=tools):
                text = prompt_sd.workspace(tools)
                self.assertIn("没有可用的联网搜索", text)
                self.assertNotIn("Call web_fetch", text)

    def test_workspace_prompt_keeps_search_snippet_rule_with_search_only(self):
        text = prompt_sd.workspace(["free_search"])
        self.assertIn("网页检索摘要只作线索", text)


if __name__ == "__main__":
    unittest.main()
