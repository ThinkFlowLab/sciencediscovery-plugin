"""MCP source tool names match the original source manifests."""
import unittest
from unittest.mock import patch

from package.plugins.research import setup_sd, sources_server


class ToolNames(unittest.IsolatedAsyncioTestCase):
    async def test_sdsources_exposes_original_europe_pmc_tool_names(self):
        names = {t.name for t in await sources_server.SERVER.list_tools()}
        self.assertTrue(
            {"europe-pmc_search", "europe-pmc_prepare_paper_download"} <= names
        )
        self.assertFalse(
            {"europe_pmc_search", "europe_pmc_prepare_paper_download"} & names
        )

    async def test_host_filter_excludes_hyphenated_europe_pmc_tools(self):
        server = sources_server.build_server({"europe_pmc_search"})
        names = {t.name for t in await server.list_tools()}
        self.assertNotIn("europe-pmc_search", names)
        self.assertNotIn("europe_pmc_search", names)
        self.assertEqual(len(names), len(setup_sd.source_contracts()) - 1)
        other = sources_server.build_server({"pubmed_search"})
        self.assertNotIn("pubmed_search", {t.name for t in await other.list_tools()})
        self.assertIn("europe-pmc_search", {t.name for t in await other.list_tools()})

    async def test_source_health_accepts_hyphenated_tool_names(self):
        names = [
            "europe-pmc_search" if n == "europe_pmc_search"
            else "europe-pmc_prepare_paper_download" if n == "europe_pmc_prepare_paper_download"
            else n
            for n in setup_sd.source_contracts()
        ]

        async def rpc(method, args):
            self.assertEqual(method, "mcp_app.list_tools")
            return dict(tools=[dict(name=n) for n in names])

        plan = dict(used={}, unavailable=[])
        self.assertEqual(await setup_sd.source_health(rpc, plan), "40 个工具可用")
