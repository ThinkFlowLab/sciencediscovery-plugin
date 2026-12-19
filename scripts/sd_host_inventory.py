"""Read WorkSwarm's host catalog via the QA profile's installed research module.

Run with PYTHONPATH pointing to that verified package's plugins directory.
Only identifiers, content hashes and status fields are exported. This is
discovery evidence, never proof that an Agent executed the listed tools.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path


def digest(text):
    return hashlib.sha256(text.strip().encode()).hexdigest() if text.strip() else None


async def catalog(api, rpc):
    root = api.PACKAGE
    version = json.loads((root / "manifest.json").read_bytes())["package"]["version"]
    result = dict(version=version, experts=[], skills=[], servers={})
    rows = (await rpc("agent_templates.list", {"filter": "local"}))["templates"]
    for folder in sorted((root / "resources/experts").glob("sd-*")):
        row = api.expert_entry(rows, folder.name)
        entry = dict(name=folder.name, selected=row["id"] if row else None)
        if row:
            info = (await rpc("agent_templates.show", {"id": row["id"]}))["template"]
            if info["id"] != row["id"] or info["installed"] != row["installed"]:
                raise ValueError("Host template changed during audit")
            persona = info.get("persona")
            local = folder / "persona" / (folder.name + ".md")
            entry.update(installed=info["installed"] is True,
                         connection=info.get("connection_state"),
                         hostSha=digest(persona) if isinstance(persona, str) else None,
                         packagedSha=digest(local.read_text(encoding="utf8")) if local.is_file() else None)
        result["experts"].append(entry)
    skills = (await rpc("skills.list", {"with_installed": True}))["skills"]
    for folder, row in api.skill_plan(root / "resources/skills", skills):
        source = (folder / "SKILL.md").read_text(encoding="utf8").split("---", 2)[-1]
        entry = dict(name=folder.name, selected=row["name"] if row else None,
                     packagedSha=digest(source))
        if row:
            info = await rpc("skills.get", {"name": row["name"]})
            if info["name"] != row["name"] or info.get("enabled") != row.get("enabled"):
                raise ValueError("Host skill changed during audit")
            entry.update(enabled=row.get("enabled") is True, hostSha=digest(info.get("content") or ""),
                         pluginManaged=api.native_skill(folder.name, info))
        result["skills"].append(entry)
    for server in ("sdresearch", "sdsources", "sdliterature"):
        tools = (await rpc("mcp_app.list_tools", {"server": server}))["tools"]
        entries = []
        for tool in tools:
            schema = tool.get("inputSchema") or {}
            entries.append(dict(name=tool["name"], properties=sorted(schema.get("properties", {})),
                                required=sorted(schema.get("required", [])),
                                schemaSha=digest(json.dumps(schema, sort_keys=True))))
        result["servers"][server] = sorted(entries, key=lambda x: x["name"])
    return result


async def main(output):
    from research import setup_sd
    async with setup_sd.local_gateway() as rpc:
        result = await catalog(setup_sd, rpc)
    with output.open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    asyncio.run(main(parser.parse_args().output))
