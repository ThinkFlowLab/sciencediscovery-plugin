"""SD built-in public record connectors, grouped under one managed stdio server."""

import sys, inspect, re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp.server.fastmcp import FastMCP
from research.literature import public_biomed_mcp, uniprot_mcp, llm_wiki_mcp
from research.literature.http_errors import attach_tool_failure_envelopes
from research.literature.tool_contract import attach_tool_input_validation

# Original manifests (packages/mcp-sources/src/public-biomed.ts) expose these
# two Europe PMC tools with a hyphen. FastMCP registers by decorator name, so
# the merged server must keep the original spelling instead of using the
# Python function name.
ORIGINAL_TOOL_NAMES = {
    "europe_pmc_search": "europe-pmc_search",
    "europe_pmc_prepare_paper_download": "europe-pmc_prepare_paper_download",
}


def build_server(excluded=()):
    """Build the complete catalog, excluding normalized --host contract keys."""
    excluded = {str(name).replace("-", "_") for name in excluded}
    server = FastMCP("sdsources")
    for module, prefix in [
        (public_biomed_mcp, ""),
        (uniprot_mcp, "uniprot_"),
        (llm_wiki_mcp, "wiki_"),
    ]:
        for name, f in inspect.getmembers(module, inspect.iscoroutinefunction):
            if name.startswith("_") or f.__module__ != module.__name__:
                continue
            contract = prefix + name
            if contract.replace("-", "_") in excluded:
                continue
            # Only the managed stdio process receives this argument. Importing
            # the module for packaging/tests must always produce the full catalog.
            server.add_tool(f, name=ORIGINAL_TOOL_NAMES.get(contract, contract))
    attach_tool_input_validation(server)
    attach_tool_failure_envelopes(server)
    return server


SERVER = build_server()
if __name__ == "__main__":
    excluded = set()
    if len(sys.argv) > 1:
        import argparse
        parser = argparse.ArgumentParser()
        parser.add_argument("--host", required=True)
        excluded = set(parser.parse_args().host.split(","))
    build_server(excluded).run(transport="stdio")
