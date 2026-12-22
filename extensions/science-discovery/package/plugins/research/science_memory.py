"""Plugin-side scientific memory: declared evidence/claims, tracing and deletion.

SD keeps this in the memory-graph sidecar (declare_evidence / declare_claim /
trace_provenance / delete_node). In the plugin the session snapshot is the
durable store; records are projected into the local graph by memory.project and
never block ordinary conversation when the memory switch is off.
"""

import json
import re
import time

from . import continuity
from .lab import digest

EVIDENCE_FIELD = "memory_evidence"
CLAIMS_FIELD = "memory_claims"
MAX_RECORDS = 200
SOURCEFILE_ALIAS = re.compile(r"sourcefile[1-9][0-9]?")
EVIDENCE_ALIAS = re.compile(r"evidence[1-9][0-9]?")
ARTIFACT_ALIAS = re.compile(r"artifact[1-9][0-9]?")

KIND_TO_LABEL = {
    "问题": "ResearchGoal",
    "主张": "Claim",
    "证据": "Evidence",
    "成果": "Artifact",
    "来源文件": "SourceFile",
    "文献": "Paper",
    "运行": "ToolCall",
    "输入文件": "SourceFile",
    "假设": "Task",
    "任务": "Task",
    "实验": "Task",
    "模型": "Model",
    "工具": "Tool",
}
TARGET_KINDS = {
    "ResearchGoal": {"问题"},
    "Artifact": {"成果", "来源文件"},
    "Task": {"任务", "假设", "实验"},
}


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def records(state, field):
    value = state.setdefault(field, [])
    if not isinstance(value, list):
        value = state[field] = []
    return value


def active_evidence(state, evidence_id):
    for item in records(state, EVIDENCE_FIELD):
        if (isinstance(item, dict) and item.get("id") == evidence_id
                and not item.get("deleted")):
            return item
    return None


def _paper(state, link):
    if not isinstance(link, str) or not link.strip() or len(link) > 512:
        return None
    needle = link.strip().casefold()
    branch = state["branches"][state["active"]]
    papers = list((branch.get("citations") or {}).values())
    papers.extend((branch.get("papers") or {}).get("rows") or [])
    for paper in papers:
        if not isinstance(paper, dict):
            continue
        fields = [paper.get("identifier"), paper.get("doi"),
                  paper.get("url"), paper.get("title")]
        for value in fields:
            text = str(value or "").strip().casefold()
            if text and (text == needle or needle in text or text in needle):
                return paper
    return None


def declare_evidence_record(state, args, uploads=None, request_id=None):
    content = args.get("content")
    if (not isinstance(content, str) or not content.strip()
            or len(content) > 2000 or continuity.forbidden(content)):
        return {"error": "invalid_evidence", "message": "证据内容必须是非空文本且不超过 2000 字。"}
    sources = [key for key in ("source_paper_link", "source_file_id", "source_webpage_link")
               if args.get(key)]
    if len(sources) != 1:
        return {"error": "no_source", "message": "必须且只能提供一个证据来源。"}
    if args.get("source_webpage_link"):
        return {"error": "source_webpage_not_supported",
                "message": "当前不支持网页证据来源，请使用文献或上传文件。"}
    locator = args.get("locator") or ""
    evidence_type = args.get("evidence_type") or "quote"
    if not isinstance(locator, str) or len(locator) > 512:
        return {"error": "invalid_locator", "message": "证据定位过长。"}
    if not isinstance(evidence_type, str) or len(evidence_type) > 64:
        return {"error": "invalid_evidence_type", "message": "证据类型无效。"}
    if args.get("source_paper_link"):
        paper = _paper(state, args["source_paper_link"])
        if not paper:
            return {"error": "source_paper_not_found",
                    "message": "当前分支没有这篇文献，请先检索并收录来源。"}
        source_kind = "paper"
        source_id = str(paper.get("identifier") or paper.get("doi") or
                        paper.get("url") or paper.get("title"))
        source_label = (str(paper.get("identifier", "")) + " · " +
                        str(paper.get("title", "")))[:280]
        paper_copy = {
            k: paper[k] for k in ("identifier", "title", "doi", "url", "year", "source")
            if isinstance(paper.get(k), (str, int))
        }
    else:
        uploads = uploads or {}
        file_id = args["source_file_id"]
        if not isinstance(file_id, str) or file_id not in uploads:
            return {"error": "source_file_not_found",
                    "message": "没有找到该上传文件，请用 query_graph 确认 file_id。"}
        path = str(uploads[file_id])
        source_kind = "source_file"
        source_id = file_id
        source_label = path.rsplit("/", 1)[-1]
        paper_copy = None
    raw = json.dumps([content, source_kind, source_id, locator,
                      evidence_type], ensure_ascii=False)
    identifier = "ev-" + digest(raw)[:16]
    items = records(state, EVIDENCE_FIELD)
    existing = active_evidence(state, identifier)
    if existing:
        return {"status": "ok", "evidence_id": identifier, "duplicate": True}
    if any(isinstance(x, dict) and x.get("id") == identifier for x in items):
        identifier = identifier + "-" + str(len(items) + 1)
    item = dict(
        id=identifier, text=content.strip(), source_kind=source_kind,
        source_id=source_id, source_label=source_label, locator=locator.strip(),
        evidence_type=evidence_type.strip(), created_at=_now(),
        request_id=request_id,
    )
    if paper_copy:
        item["paper"] = paper_copy
    items.append(item)
    del items[:-MAX_RECORDS]
    return {"status": "ok", "evidence_id": identifier}


def resolve_artifact_version(state, value):
    if not isinstance(value, str) or len(value) > 80:
        return None
    match = re.fullmatch(r"(?:version-|result-)?(\d{1,9})", value.strip())
    if not match:
        return None
    ident = int(match.group(1))
    for version in state.get("versions", []):
        if (isinstance(version, dict) and version.get("id") == ident
                and not version.get("cut")
                and isinstance(version.get("text"), str)
                and digest(version["text"]) == version.get("sha")):
            return version
    return None


def declare_claim_record(state, args, request_id=None):
    text = args.get("content")
    if (not isinstance(text, str) or not text.strip() or len(text) > 2000
            or continuity.forbidden(text)):
        return {"error": "invalid_claim", "message": "主张内容必须是非空文本且不超过 2000 字。"}
    evidence_refs = args.get("cites_evidence_aliases") or {}
    artifact_refs = args.get("cites_artifact_aliases") or {}
    if not isinstance(evidence_refs, dict) or not isinstance(artifact_refs, dict):
        return {"error": "invalid_citation", "message": "引用别名必须是对象。"}
    if len(evidence_refs) + len(artifact_refs) == 0:
        return {"error": "claim_needs_citation", "message": "主张至少需要引用一个证据或成果。"}
    if len(evidence_refs) + len(artifact_refs) > 20:
        return {"error": "too_many_citations", "message": "单条主张引用过多。"}
    cites, chip_map = {}, {}
    for source, kind, pattern in (
        (evidence_refs, "evidence", EVIDENCE_ALIAS),
        (artifact_refs, "artifact", ARTIFACT_ALIAS),
    ):
        for alias, target in source.items():
            if (not isinstance(alias, str) or not pattern.fullmatch(alias)
                    or not isinstance(target, str) or not target.strip()):
                return {"error": "invalid_citation_alias",
                        "message": "引用别名格式或目标无效。"}
            if kind == "evidence":
                evidence = active_evidence(state, target)
                if not evidence:
                    return {"error": "evidence_not_found",
                            "message": "找不到可用的证据 " + target + "，请先 declare_evidence。"}
                cites[alias] = {"kind": "evidence", "id": target}
                chip_map[alias] = {"kind": "evidence", "label": alias, "id": target}
            else:
                version = resolve_artifact_version(state, target)
                if not version:
                    return {"error": "artifact_version_not_found",
                            "message": "找不到可用的成果版本 " + target + "。"}
                vid = "version-" + str(version["id"])
                cites[alias] = {"kind": "artifact", "id": vid}
                chip_map[alias] = {"kind": "artifact", "label": alias, "id": vid,
                                   "version": version["id"]}
    claim_type = args.get("claim_type") or "claim"
    confidence = args.get("confidence") or "medium"
    locator = args.get("locator") or ""
    for field, value, size in (("claim_type", claim_type, 64),
                               ("confidence", confidence, 32),
                               ("locator", locator, 512)):
        if not isinstance(value, str) or len(value) > size:
            return {"error": "invalid_claim_field", "message": "主张字段无效。"}
    identifier = "claim-" + digest(json.dumps(
        [text.strip(), claim_type, sorted(cites.items())],
        ensure_ascii=False, sort_keys=True))[:16]
    items = records(state, CLAIMS_FIELD)
    for existing in items:
        if (isinstance(existing, dict) and existing.get("id") == identifier
                and not existing.get("deleted")):
            return {"status": "ok", "claim_id": identifier,
                    "chip_map": existing.get("chip_map", chip_map), "duplicate": True}
    item = dict(
        id=identifier, text=text.strip(), claim_type=claim_type.strip(),
        confidence=confidence.strip(), locator=locator.strip(),
        cites=cites, chip_map=chip_map, request_id=request_id, created_at=_now(),
    )
    items.append(item)
    del items[:-MAX_RECORDS]
    return {"status": "ok", "claim_id": identifier, "chip_map": chip_map}


def attach_report(state, request_id, version):
    """Freeze memory claims and chips onto the report version of the same turn."""
    if not isinstance(version, dict) or version.get("id") is None:
        return
    version_id = version["id"]
    chip_map = dict(version.get("memory_chip_map") or {})
    claims = records(state, CLAIMS_FIELD)
    evidence = records(state, EVIDENCE_FIELD)
    changed = False
    for claim in claims:
        if (not isinstance(claim, dict) or claim.get("deleted")
                or claim.get("report_version") is not None):
            continue
        if request_id and claim.get("request_id") not in (None, request_id):
            continue
        if claim.get("request_id") is None and not version.get("memory_chip_map"):
            # Never borrow a claim from an unrelated earlier turn.
            continue
        claim["report_version"] = version_id
        claim["report_sha"] = version.get("sha")
        for alias, chip in (claim.get("chip_map") or {}).items():
            item = dict(chip)
            if chip.get("kind") == "evidence":
                record = next((e for e in evidence if isinstance(e, dict)
                               and e.get("id") == chip.get("id")), None)
                if not record or record.get("deleted"):
                    continue
                item.update(text=record.get("text", ""),
                            source_label=record.get("source_label", ""))
            elif chip.get("kind") == "artifact":
                target = resolve_artifact_version(state, str(chip.get("id", "")))
                if not target:
                    continue
                item.update(text=target.get("text", "")[:5000],
                            sha=target.get("sha"), version=target["id"],
                            filename=target.get("file") or f"成果-v{target['id']}.md")
            chip_map[alias] = item
        changed = True
    # Source-file claims arrive through report_files.attach; record them too so
    # query and trace see them without altering the report's frozen chips.
    input_by_alias = {
        item.get("alias"): item for item in (version.get("inputs") or [])
        if isinstance(item, dict) and item.get("alias")
    }
    versions = {v.get("id"): v for v in state.get("versions", []) if isinstance(v, dict)}
    for index, claim in enumerate(version.get("file_claims") or []):
        if not isinstance(claim, dict):
            continue
        aliases = [a for a in (claim.get("aliases") or []) if a in input_by_alias]
        if not aliases:
            continue
        cid = "claim-v%d-%d" % (version_id, index)
        if any(isinstance(c, dict) and c.get("id") == cid for c in claims):
            continue
        cites = {}
        for alias in aliases:
            item = input_by_alias[alias]
            source = versions.get(item.get("id"), {})
            target_key = "v" + str(item.get("id"))
            cites[alias] = {"kind": "sourcefile", "id": target_key}
        claims.append(dict(
            id=cid, text=str(claim.get("text") or "")[:2000],
            claim_type="claim", confidence="medium", locator="",
            cites=cites, chip_map={}, request_id=version.get("turn"),
            created_at=_now(), report_version=version_id,
            report_sha=version.get("sha"),
        ))
        changed = True
    if chip_map:
        version["memory_chip_map"] = chip_map
        version.setdefault("reference_schema", 1)
        changed = True
    if changed:
        del claims[:-MAX_RECORDS]


def delete_record(state, node_type, node_id):
    kind = {"证据": "evidence", "主张": "claim"}.get(node_type, node_type)
    if kind not in ("evidence", "claim"):
        return {"error": "invalid_node_type", "message": "只能删除 evidence 或 claim。"}
    if not isinstance(node_id, str) or not node_id or len(node_id) > 160:
        return {"error": "invalid_node_id", "message": "记忆编号无效。"}
    field = EVIDENCE_FIELD if kind == "evidence" else CLAIMS_FIELD
    for item in records(state, field):
        if (isinstance(item, dict) and item.get("id") == node_id
                and not item.get("deleted")):
            item["deleted"] = True
            item["deleted_at"] = _now()
            return {"status": "ok", "deleted": node_id, "node_type": kind}
    return {"error": "memory_not_found", "message": "找不到可删除的记忆节点。"}


def lookup_hits(state, query):
    terms = set(str(query).casefold().split())
    if not terms:
        return []
    hits = []
    for field, kind, label in ((EVIDENCE_FIELD, "evidence", "证据"),
                               (CLAIMS_FIELD, "claim", "主张")):
        for item in state.get(field, []) or []:
            if (not isinstance(item, dict) or item.get("deleted")
                    or not isinstance(item.get("text"), str)):
                continue
            title = item["text"][:240]
            if any(term in title.casefold() for term in terms):
                extra = dict(title=title, kind=kind)
                if kind == "evidence":
                    extra.update(evidence_id=item.get("id"),
                                 source_label=item.get("source_label", ""))
                else:
                    extra.update(claim_id=item.get("id"))
                hits.append(dict(id=item["id"], label=label, extra=extra))
    return hits


def trace_graph(state, node_id, target_label="ResearchGoal", max_hops=24):
    from . import memory

    if not isinstance(node_id, str) or not node_id.strip() or len(node_id) > 160:
        return {"error": "invalid_node_id", "message": "节点编号无效。"}
    if target_label not in TARGET_KINDS:
        return {"error": "invalid_target_label", "message": "不支持的目标节点类型。"}
    if type(max_hops) is not int or not 1 <= max_hops <= 32:
        return {"error": "invalid_max_hops", "message": "max_hops 必须在 1 到 32 之间。"}
    graph = memory.project(memory.snapshot(state))
    nodes = {node["key"]: node for node in graph["nodes"]}
    if node_id not in nodes:
        return {"error": "not_found", "message": "找不到起始节点。"}
    targets = TARGET_KINDS[target_label]
    adjacency = {}
    for source, target, relation in graph["edges"]:
        if source in nodes and target in nodes:
            adjacency.setdefault(source, []).append((target, relation))
            adjacency.setdefault(target, []).append((source, relation))

    def shaped(key, via_edge="", terminal=False):
        node = nodes[key]
        kind = node.get("kind") or ""
        return dict(
            id=key, key=key, kind=kind, label=KIND_TO_LABEL.get(kind, kind or "Node"),
            excerpt=str(node.get("title") or "")[:200], via_edge=via_edge,
            is_terminal=terminal,
        )

    start = shaped(node_id)
    if (nodes[node_id].get("kind") or "") in targets:
        start["is_terminal"] = True
        return dict(startNode=start, chain=[start], broken=False,
                    truncated=False, reason="")
    queue = [(node_id, 0, [start])]
    seen = {node_id}
    frontier_has_more = False
    while queue:
        current, depth, path = queue.pop(0)
        if depth >= max_hops:
            if any(nxt not in seen for nxt, _ in adjacency.get(current, [])):
                frontier_has_more = True
            continue
        for nxt, relation in adjacency.get(current, []):
            if nxt in seen:
                continue
            seen.add(nxt)
            terminal = (nodes[nxt].get("kind") or "") in targets
            item = shaped(nxt, relation, terminal)
            new_path = path + [item]
            if terminal:
                return dict(startNode=start, chain=new_path, broken=False,
                            truncated=False, reason="")
            queue.append((nxt, depth + 1, new_path))
    if frontier_has_more:
        return dict(startNode=start, chain=[start], broken=False,
                    truncated=True, reason="达到跳数上限，溯源链未走完。")
    return dict(startNode=start, chain=[start], broken=True, truncated=False,
                reason="找不到通往研究目标的来源链（断点：" + node_id + "）。")


# --- async tool entry points -------------------------------------------------

async def mutate(ops, change):
    from . import recovery
    from .extension import STATE, unpack

    for _ in range(4):
        snap = await recovery.get(ops, STATE)
        state = unpack(snap)
        result = change(state)
        if "error" in result:
            return result
        try:
            await recovery.put(ops, STATE, state, expected_version=snap.version)
            return result
        except RuntimeError:
            continue
    return {"error": "state_conflict", "message": "会话状态已变化，请重试。"}


async def declare_evidence_tool(ops, turn, args, files):
    request = turn.get("request_id")

    def change(state):
        return declare_evidence_record(state, args, files, request)

    return await mutate(ops, change)


async def declare_claim_tool(ops, turn, args):
    request = turn.get("request_id")

    def change(state):
        return declare_claim_record(state, args, request)

    return await mutate(ops, change)


async def delete_tool(ops, args):
    node_type = args.get("node_type")
    node_id = args.get("node_id")

    def change(state):
        return delete_record(state, node_type, node_id)

    return await mutate(ops, change)
