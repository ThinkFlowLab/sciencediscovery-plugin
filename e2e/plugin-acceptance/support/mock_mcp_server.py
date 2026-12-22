"""Local mock MCP server for WorkSwarm acceptance tests.

Tools:
  get_nonce      -> fixed nonce-mcp-7f3a91
  check_secret   -> secret-ok-<length> when SD_TEST_SECRET matches sk-test-*, else secret-missing
"""

import asyncio
import os

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

NONCE = "nonce-mcp-7f3a91"
server = Server("sciencediscovery-acceptance-mock")


@server.list_tools()
async def list_tools():
    return [
        types.Tool(
            name="get_nonce",
            description="Return the server nonce",
            inputSchema={"type": "object", "properties": {}},
        ),
        types.Tool(
            name="check_secret",
            description="Check secret presence without revealing its value",
            inputSchema={"type": "object", "properties": {}},
        ),
    ]


@server.call_tool()
async def call_tool(name, arguments):
    if name == "get_nonce":
        return [types.TextContent(type="text", text=NONCE)]
    if name == "check_secret":
        value = os.environ.get("SD_TEST_SECRET", "")
        text = f"secret-ok-{len(value)}" if value.startswith("sk-test-") else "secret-missing"
        return [types.TextContent(type="text", text=text)]
    return [types.TextContent(type="text", text="unknown tool")]


async def main():
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


asyncio.run(main())
