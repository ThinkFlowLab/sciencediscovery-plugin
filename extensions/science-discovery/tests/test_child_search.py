"""Exercise the public registration event without writing to WorkSwarm."""
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, patch

from openjiuwen.core.events import Event
from openjiuwen.core.events.builtins.event_types.agent_register import (
    AgentRegisterInput, prepare_agent_register_input,
)
from openjiuwen.core.foundation.tool import ToolCard
from openjiuwen.core.single_agent.schema.agent_card import AgentCard
from openjiuwen.harness.schema.config import SubAgentConfig

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import agent_tools


def event(name="general-purpose", tools=("fetch_webpage",)):
    config = SubAgentConfig(
        agent_card=AgentCard(name=name), system_prompt="retain",
        tools=[ToolCard(name=k, id=k) for k in tools],
    )
    return Event("agent.register", AgentRegisterInput.from_subagent_config(config))


class ChildSearch(unittest.IsolatedAsyncioTestCase):
    async def dispatch(self, item):
        handler = AsyncMock(return_value="registered")
        self.assertEqual(await agent_tools.register_child(item, None, handler), "registered")
        handler.assert_awaited_once()
        return handler.await_args.args[0]

    async def test_only_add_missing_public_tool(self):
        original = event()
        updated = await self.dispatch(original)
        child = prepare_agent_register_input(updated.event_input).subagent_config
        self.assertEqual(child.system_prompt, "retain")
        self.assertEqual(child.tools[:-1], original.event_input.subagent_config.tools)
        self.assertEqual(len(original.event_input.subagent_config.tools), 1)
        tool = child.tools[-1]
        self.assertEqual(tool.card.name, "search_literature")
        self.assertNotIn("host", tool.card.input_params["properties"]["source"]["enum"])
        self.assertIn("host", agent_tools.SPECS["search_literature"][1]["source"]["enum"])
        with patch.object(agent_tools.setup_sd, "search", AsyncMock(return_value=dict(rows=[]))) as search:
            result = await tool.invoke({"query": "bird navigation", "limit": 3})
            self.assertNotIn("error", result)
            search.assert_awaited_once_with("bird navigation", "all", 3)
            self.assertFalse(result["saved"])
            await tool.invoke({"query": "navigation", "source": "crossref"})
            search.assert_awaited_with("navigation", "crossref", 5)
        self.assertIs(await self.dispatch(updated), updated)

    async def test_host_priority_and_scope(self):
        for item in (event("planner"), event(tools=()), event(tools=("read_file",)),
                     event(tools=("fetch_webpage", "search_literature"))):
            self.assertIs(await self.dispatch(item), item)
        with patch.object(agent_tools.setup_sd, "search", AsyncMock()) as search:
            for params in (dict(source="host"), dict(query="password=private"), dict(limit=True),
                           dict(source="custom"), dict(limit=11)):
                result = await agent_tools.child_literature(**{"query": "bird navigation", **params})
                self.assertIn("error", result)
            search.assert_not_awaited()
