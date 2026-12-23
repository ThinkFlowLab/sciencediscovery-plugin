"""Contract checks for the two real MCP catalogs in the plugin."""
import unittest
from unittest.mock import AsyncMock

from package.plugins.research import setup_sd, sources_server
from package.plugins.research.literature import server


class LiteratureRegistry(unittest.IsolatedAsyncioTestCase):
    async def test_names_and_extended_parameters(self):
        def schemas(tools):
            return {t.name.replace("-", "_"): t.inputSchema["properties"] for t in tools}

        source = schemas(await sources_server.SERVER.list_tools())
        aggregate = schemas(await server.SERVER.list_tools())
        self.assertEqual(set(aggregate), setup_sd.LITERATURE_SEARCHES)
        self.assertFalse(source.keys() & aggregate.keys())
        self.assertTrue(setup_sd.SOURCE_SEARCHES <= source.keys())
        self.assertIn("offset", source["arxiv_search"])
        for name in ("arxiv_search", "pubmed_search", "europe_pmc_search"):
            self.assertTrue({"from_date", "to_date"} <= source[name].keys())
        self.assertIn("identifier", source["arxiv_get_paper"])
        names = {t.name for t in await sources_server.SERVER.list_tools()}
        self.assertTrue({"europe-pmc_search", "europe-pmc_prepare_paper_download"} <= names)
        self.assertIn("arxivid", aggregate["search"]["source"]["enum"])

    async def test_unrestarted_host_is_visible(self):
        async def status(names, name="sdliterature"):
            rpc = AsyncMock(return_value={"tools": [{"name": t} for t in names]})
            return await setup_sd.check_tools(rpc, name)

        self.assertIn("重启", await status(setup_sd.LITERATURE_SEARCHES | setup_sd.SOURCE_SEARCHES))
        self.assertIn("5 个工具", await status(setup_sd.LITERATURE_SEARCHES))
        with self.assertRaises(setup_sd.CheckFailed):
            await status(setup_sd.SOURCE_SEARCHES - {"arxiv_get_paper"}, "sdsources")
