"""Bind user-selected WorkSwarm text attachments to the report that cites them."""
import asyncio
from pathlib import Path
import re

from . import continuity, lab, memory, recovery, report_files, setup_sd


async def uploads(ops):
    """Only accept assets registered in this local session by WorkSwarm."""
    ctx = ops.session_context
    async with asyncio.timeout(7), setup_sd.local_gateway() as rpc:
        meta = await rpc("session.get_metadata", {"session_id": ctx.session_id})
        continuity.domain(meta, ctx)
        response = await rpc("session.assets.list", {"session_id": ctx.session_id})
    result = {}
    for asset in response.get("assets", []):
        path = Path(asset.get("path") or "")
        key = asset.get("asset_id")
        if (asset.get("source") == "upload" and key and path.is_absolute()
                and not path.name.startswith(".") and path.suffix.lower() in report_files.FORMATS):
            result[key] = str(path)
    return result


def lookup(state, files, query):
    terms = set(query.casefold().split())
    hits = []
    for key, path in files.items():
        hits.append(dict(id=key, label="SourceFile", extra=dict(file_id=key, filename=Path(path).name)))
    for item in memory.project(memory.snapshot(state))["nodes"]:
        hits.append(dict(id=item["key"], label=item["kind"], extra=dict(title=item["title"][:240])))
    from . import science_memory
    hits.extend(science_memory.lookup_hits(state, query))
    def rank(hit):
        title = " ".join(hit["extra"].values()).casefold()
        return sum(term in title for term in terms)
    matches = sorted(filter(rank, hits), key=rank, reverse=True)
    return dict(hits=matches[:25], total=len(matches), truncated=len(matches) > 25)


async def invoke(host, ops, turn, name, args):
    from .extension import STATE, graph_setting, unpack
    sid = host.sid(ops)
    request = turn.get("request_id")

    def active():
        return (request and turn.get("request_id") == request and turn.get("user_query")
                and host.sid(ops) == sid and host.inflight.get(sid) is turn
                and not any(turn.get(k) for k in ("exited", "lookup_only", "brief", "conversation_only",
                                                   "native_search", "local_reply")))

    if not active():
        return dict(error="inactive_tool_context")
    pref = await recovery.get(ops, graph_setting(ops))
    if pref.exists and pref.value.get("disabled"):
        return dict(error="graph_disabled")
    state = unpack(await recovery.get(ops, STATE))
    files = {}
    scope = (sid, request, state["active"])
    from . import science_memory
    if name == "declare_evidence":
        files = await uploads(ops) if args.get("source_file_id") else {}
        if not active():
            return dict(error="inactive_tool_context")
        return await science_memory.declare_evidence_tool(ops, turn, args, files)
    if name == "trace_provenance":
        state = unpack(await recovery.get(ops, STATE))
        if not active():
            return dict(error="inactive_tool_context")
        return science_memory.trace_graph(
            state, args.get("node_id"), args.get("target_label", "ResearchGoal"),
            args.get("max_hops", 24))
    if name == "get_chain":
        state = unpack(await recovery.get(ops, STATE))
        if not active():
            return dict(error="inactive_tool_context")
        return science_memory.chain_graph(
            state, args.get("node_id"), args.get("kind", "upstream"),
            args.get("max_hops", 24))
    if name == "chain_exists":
        state = unpack(await recovery.get(ops, STATE))
        if not active():
            return dict(error="inactive_tool_context")
        return science_memory.chain_exists_tool(
            state, args.get("node_id"), args.get("kinds"))
    if name == "delete_memory":
        result = await science_memory.delete_tool(ops, args)
        if not active():
            return dict(error="inactive_tool_context")
        return result
    if name == "query_graph":
        query = args.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 512:
            return dict(error="invalid_query")
        files = await uploads(ops)
        if not active():
            return dict(error="inactive_tool_context")
        result = lookup(state, files, query)
        seen = turn.setdefault("graph_uploads", {})
        for hit in result["hits"]:
            if hit["label"] == "SourceFile":
                seen[hit["id"]] = (scope, files[hit["id"]])
        return result

    text = args.get("content")
    refs = args.get("cites_source_file_aliases") or {}
    evidence_refs = args.get("cites_evidence_aliases") or {}
    artifact_refs = args.get("cites_artifact_aliases") or {}
    if args.get("cites_dbrecord_aliases") or args.get("cites_db_record_aliases"):
        return dict(error="db_record_not_found", message="本会话没有该数据库记录（当前插件未接入 db_search 记录）。")
    if (not isinstance(text, str) or not text.strip() or len(text) > 2000
            or continuity.forbidden(text) or not isinstance(refs, dict)
            or not isinstance(evidence_refs, dict) or not isinstance(artifact_refs, dict)
            or args.get("artifact_id")):
        return dict(error="expected_text_file_claim")
    memory_result = None
    if evidence_refs or artifact_refs:
        memory_result = await science_memory.declare_claim_tool(ops, turn, args)
        if not active():
            return dict(error="inactive_tool_context")
        if "error" in memory_result:
            return memory_result
    if not refs:
        if memory_result is None:
            return dict(error="no_cites_target", message="主张至少需要引用一个来源。")
        return memory_result
    if not 1 <= len(refs) <= 3:
        return dict(error="source_limit")
    files = await uploads(ops)
    if not active():
        return dict(error="inactive_tool_context")
    pending = turn.get("file_claims") or dict(scope=scope, files={}, claims=[])
    if pending["scope"] != scope or len(pending["claims"]) >= 50:
        return dict(error="claim_scope_or_limit")
    snapshots = dict(pending["files"])
    for alias, key in refs.items():
        if (not re.fullmatch(r"sourcefile[1-9][0-9]?", alias) or not isinstance(key, str)
                or key not in files or turn.get("graph_uploads", {}).get(key) != (scope, files[key])):
            return dict(error="unknown_source_file", message="Use query_graph with the uploaded filename first.")
        if alias in snapshots and snapshots[alias]["key"] != key:
            return dict(error="alias_conflict")
        if alias in snapshots:
            continue
        if len(snapshots) >= 3:
            return dict(error="source_limit")
        path = files[key]
        options = dict(file_path=path)
        check = await ops.tool.check("read_file", options)
        if check.decision != "allow":
            return dict(error="host_permission_required" if check.decision == "ask" else "host_denied")
        if not active():
            return dict(error="inactive_tool_context")
        reply = await ops.tool.call("read_file", options)
        data = getattr(reply.result, "data", None)
        if not getattr(reply.result, "success", False) or not isinstance(data, dict):
            return dict(error="source_unavailable")
        lines = (data.get("content") or "").splitlines()
        if (data.get("file_path") != path or not lines or data.get("start_line") != 1
                or data.get("line_count") != len(lines) or data.get("end_line") != len(lines)
                or len(lines) >= 2000 or any(not line.startswith(f"{i:6}\t") for i, line in enumerate(lines, 1))):
            return dict(error="incomplete_source")
        content = "\n".join(line[7:] for line in lines)
        if len(content) > 50000 or not content.strip() or continuity.forbidden(content):
            return dict(error="source_not_eligible")
        snapshots[alias] = dict(key=key, name=Path(path).name, text=content)
    if not active():
        return dict(error="inactive_tool_context")
    claim = dict(text=text, aliases=list(refs))
    if claim not in pending["claims"]:
        pending["claims"].append(claim)
    pending["files"] = snapshots
    turn["file_claims"] = pending
    result = dict(status="pending_artifact", claim_id="claim-" + str(pending["claims"].index(claim)+1),
                  aliases=list(refs), message="Call declare_artifact last to commit the file citations.")
    if memory_result is not None:
        result["claim_id"] = memory_result.get("claim_id", result["claim_id"])
        result["chip_map"] = memory_result.get("chip_map", {})
    return result


def attach(state, turn, sid, body):
    """Prepare verified input versions on the same uncommitted copy as the report."""
    pending = turn.get("file_claims")
    if not pending:
        return {}
    if pending["scope"] != (sid, turn["request_id"], state["active"]):
        raise ValueError("claim_scope_changed")
    tokens = set(re.findall(r"\[(sourcefile[1-9][0-9]?)\]", body))
    if tokens != pending["files"].keys():
        raise ValueError("citation_alias_mismatch")
    inputs = []
    for alias, src in pending["files"].items():
        key = "upload-" + lab.digest(turn["request_id"] + "/" + alias)
        if not report_files.save_text(state, "uploads/" + src["name"], src["text"], None, key):
            raise ValueError("source_snapshot_failed")
        v = state["versions"][-1]
        v.update(upload_id=src["key"], normalized=True)
        inputs.append(dict(id=v["id"], sha=v["sha"], sourcefile=True, alias=alias))
    return dict(file_claims=pending["claims"], inputs=inputs, reference_schema=1, sources=[], citations=[])
