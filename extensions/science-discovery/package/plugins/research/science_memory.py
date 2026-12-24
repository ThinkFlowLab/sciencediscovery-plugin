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
    "Task": {"任务", "假设", "实验", "搜索"},
    "Evidence": {"证据"},
    "Claim": {"主张"},
    "Paper": {"文献"},
    "SourceFile": {"来源文件", "输入文件"},
    "ToolCall": {"运行"},
    "Code": {"运行"},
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
    if not sources:
        return {"error": "no_source",
                "message": "证据必须提供一个来源：source_paper_link、source_file_id（已上传 PDF）或 source_webpage_link。"}
    if len(sources) > 1:
        return {"error": "ambiguous_source",
                "message": "只能提供一个证据来源，不能同时传多个。"}
    if args.get("source_webpage_link"):
        return {"error": "source_webpage_not_found",
                "message": "本会话没有可用的网页全文节点，网页不能作为证据来源；请改用文献或 PDF 文件。"}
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
        abstract = paper.get("abstract")
        if isinstance(abstract, str) and abstract.strip():
            paper_copy["abstract"] = abstract.strip()[:5000]
    else:
        uploads = uploads or {}
        file_id = args["source_file_id"]
        if not isinstance(file_id, str) or file_id not in uploads:
            return {"error": "source_file_not_found",
                    "message": "没有找到该上传文件，请用 query_graph 确认 file_id。"}
        path = str(uploads[file_id])
        if not path.lower().endswith(".pdf"):
            return {"error": "source_file_not_pdf",
                    "message": "只有 PDF 文件可以作为 Evidence 来源；CSV/图片等数据文件请用 declare_claim 的 cites_source_file_aliases 直接支撑主张。"}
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
        return {"error": "no_cites_target", "message": "主张至少需要引用一个证据、成果或来源文件。"}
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
                for key in ("source_kind", "source_id", "locator", "evidence_type",
                            "created_at", "paper"):
                    value = record.get(key)
                    if value not in (None, "", {}, []):
                        item[key] = value
                if record.get("source_kind") == "source_file":
                    for source in state.get("versions", []):
                        if (isinstance(source, dict)
                                and source.get("upload_id") == record.get("source_id")):
                            item.update(
                                source_version=source.get("id"),
                                source_filename=source.get("file") or record.get("source_label"),
                                source_mime=source.get("source_mime"),
                            )
                            if isinstance(source.get("text"), str):
                                item["source_text"] = source["text"][:5000]
                            break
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
        return {"error": "bad_request", "code": "bad_request", "message": "node_id must be non-empty"}
    if target_label not in TARGET_KINDS:
        return {"error": "bad_request", "code": "bad_request", "message": f"unknown target label: {target_label}"}
    if type(max_hops) is not int or not 1 <= max_hops <= 32:
        return {"error": "bad_request", "code": "bad_request", "message": "max_hops must be in [1, 32]"}
    graph = memory.project(memory.snapshot(state))
    nodes = {node["key"]: node for node in graph["nodes"]}
    if node_id not in nodes:
        return {"error": "not_found", "code": "not_found", "message": f"node not found: {node_id}"}
    targets = TARGET_KINDS[target_label]
    adjacency = {}
    for source, target, relation in graph["edges"]:
        if source in nodes and target in nodes:
            adjacency.setdefault(source, []).append((target, relation))
            adjacency.setdefault(target, []).append((source, relation))

    def shaped(key, via_edge="", terminal=False):
        node = nodes[key]
        kind = node.get("kind") or ""
        label = KIND_TO_LABEL.get(kind, kind or "Node")
        excerpt = str(node.get("title") or "")[:200]
        return dict(
            id=key, key=key, kind=kind, label=label,
            excerpt=excerpt, via_edge=via_edge,
            is_terminal=terminal,
            node=dict(label=label, id=key, title=excerpt, kind=kind),
        )

    start = shaped(node_id)
    if (nodes[node_id].get("kind") or "") in targets:
        start["is_terminal"] = True
        return dict(startNode=start, chain=[start], broken=False,
                    truncated=False, reason=f"reached terminal node {target_label}")
    queue = [(node_id, 0, [start])]
    seen = {node_id}
    frontier_has_more = False
    last_node = node_id
    while queue:
        current, depth, path = queue.pop(0)
        last_node = current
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
                            truncated=False, reason=f"reached terminal node {target_label}")
            queue.append((nxt, depth + 1, new_path))
    if frontier_has_more:
        return dict(startNode=start, chain=[start], broken=False,
                    truncated=True, reason=f"truncated at max_hops={max_hops}")
    return dict(startNode=start, chain=[start], broken=True, truncated=False,
                reason=f"no upstream of {last_node}")


# SD sidecar button-level chain table (services/memory-graph query.py).
# The plugin graph stores Chinese labels/relations, so these hops are mapped
# onto our local property graph while keeping SD's all-or-nothing semantics:
# a broken hop empties the whole chain, and chain_exists uses the same walk.
SD_BUTTON_CHAIN_HOPS = {
    "viewPrevTask": [("next", "in", "Task", "1", 1)],
    "viewNextTask": [("next", "out", "Task", "1", 1)],
    "viewGoal": [("next", "in", "ResearchGoal", "1..")],
    "viewInput": [("input", "in", "Artifact", "1", 1)],
    "viewOutput": [("produces", "out", "Artifact")],
    "viewProducingTask": [("produces", "in", "ToolCall")],
    "viewExtractedEvidence": [("extracts", "out", "Evidence")],
    "viewCitingClaim": [("extracts", "out", "Evidence"), ("supports", "out", "Claim")],
    "viewCitingArtifact": [
        ("extracts", "out", "Evidence"),
        ("supports", "out", "Claim"),
        ("stated_in", "out", "Artifact"),
    ],
    "viewSearchingTask": [("produces", "in", "ToolCall", "1", 1)],
    "viewSourcePaper": [("extracts", "in", "Paper", "1", 1)],
    "viewCitingClaimForEvidence": [("supports", "out", "Claim")],
    "viewCitingArtifactForEvidence": [
        ("supports", "out", "Claim"),
        ("stated_in", "out", "Artifact"),
    ],
    "viewCitingEvidenceForClaim": [("supports", "in", "Evidence", "1", None, True)],
    "viewCitingDbRecordForClaim": [("supports", "in", "DbRecord", "1", None, True)],
    "viewCitingSourceFileForClaim": [("supports", "in", "SourceFile", "1", None, True)],
    "viewContainingArtifact": [("stated_in", "out", "Artifact", "1", 1)],
    "viewContainedClaims": [("stated_in", "in", "Claim")],
    "viewCitingClaimForArtifact": [("supports", "out", "Claim")],
    "viewProducingCode": [("produces", "in", "Code", "1", 1)],
    "viewCitingEvidenceForArtifact": [
        ("stated_in", "in", "Claim"),
        ("supports", "in", "Evidence"),
    ],
    "viewCitedPaper": [
        ("stated_in", "in", "Claim"),
        ("supports", "in", "Evidence"),
        ("extracts", "in", "Paper"),
    ],
    "viewRelatedTask": [
        ("produces", "in", "Code"),
        ("produces", "in", "ToolCall"),
        ("next", "in", "ResearchGoal", "1.."),
    ],
    "viewCitingClaimForDbRecord": [("supports", "out", "Claim")],
    "viewSearchingTaskForDbRecord": [("produces", "in", "ToolCall", "1", 1)],
    "viewExtractedEvidenceForWebPage": [("extracts", "out", "Evidence")],
    "viewCitingClaimForWebPage": [
        ("extracts", "out", "Evidence"),
        ("supports", "out", "Claim"),
    ],
    "viewCitingArtifactForWebPage": [
        ("extracts", "out", "Evidence"),
        ("supports", "out", "Claim"),
        ("stated_in", "out", "Artifact"),
    ],
    "viewSearchingTaskForWebPage": [("produces", "in", "ToolCall", "1", 1)],
}
SD_LABEL_KINDS = {
    "ResearchGoal": {"问题"},
    "Claim": {"主张"},
    "Evidence": {"证据"},
    "Artifact": {"成果"},
    "SourceFile": {"来源文件", "输入文件"},
    "Paper": {"文献"},
    "Task": {"任务", "假设", "实验", "演化", "搜索", "方向", "设计"},
    "ToolCall": {"运行"},
    "Code": {"工具", "模型"},
    "DbRecord": set(),
    "WebPage": set(),
}
SD_EDGE_RELATIONS = {
    "extracts": {"提取自", "题录来源"},
    "supports": {"支持", "依据标注", "引用文件"},
    "stated_in": {"出自"},
    "produces": {"生成", "评分", "评估", "调用记录"},
    "input": {"引用文件", "引用成果", "引用证据", "证据快照", "输入版本",
              "输入文件", "分析输入"},
    "next": {"下一版", "形成", "展开", "研究树", "记录", "实验设计",
             "搜索", "关联实验"},
    "contains": {"候选"},
}
SD_RELATION_EDGE = {
    "提取自": "extracts", "题录来源": "extracts",
    "支持": "supports", "依据标注": "supports", "引用文件": "supports",
    "出自": "stated_in",
    "生成": "produces", "评分": "produces", "评估": "produces", "调用记录": "produces",
    "引用成果": "input", "引用证据": "input", "证据快照": "input",
    "输入版本": "input", "输入文件": "input", "分析输入": "input",
    "下一版": "next", "形成": "next", "展开": "next", "研究树": "next",
    "记录": "next", "实验设计": "next", "搜索": "next", "关联实验": "next",
    "候选": "contains",
}
SD_LABEL_BY_KIND = {}
for _sd_label, _kinds in SD_LABEL_KINDS.items():
    for _kind in _kinds:
        SD_LABEL_BY_KIND.setdefault(_kind, _sd_label)


def _plugin_kind(node):
    return str((node or {}).get("kind") or "")


def _sd_label(node):
    return SD_LABEL_BY_KIND.get(_plugin_kind(node), _plugin_kind(node) or "Node")


def _sd_target_label(node):
    label = _sd_label(node)
    return label if label in SD_LABEL_KINDS else _plugin_kind(node)


def button_chain_graph(state, node_id, kind, max_hops=24):
    """SD get_chain / chain_exists button walk over the plugin property graph."""
    from . import memory

    if kind not in SD_BUTTON_CHAIN_HOPS:
        return {"error": "bad_request", "code": "bad_request",
                "message": f"unknown chain kind: {kind}"}
    if not isinstance(node_id, str) or not node_id.strip() or len(node_id) > 160:
        return {"error": "bad_request", "code": "bad_request",
                "message": "node_id must be non-empty"}
    graph = memory.project(memory.snapshot(state))
    nodes = {node["key"]: node for node in graph["nodes"]}
    # Support SD Artifact composite IDs (`artifact#version`) and version-N ids
    # when callers resolve them from exported artifacts.
    candidate = node_id
    if candidate not in nodes and candidate.startswith("version-"):
        candidate = "v" + candidate.split("-", 1)[1]
    if candidate not in nodes and "#" in candidate:
        base, _, version = candidate.partition("#")
        for key, node in nodes.items():
            if _sd_label(node) == "Artifact" and str(key) in (version, "v" + version):
                candidate = key
                break
        if candidate not in nodes and base in nodes:
            candidate = base
    if candidate not in nodes:
        return {"error": "not_found", "code": "not_found",
                "message": f"node not found: {node_id}"}
    outgoing, incoming = {}, {}
    for source, target, relation in graph["edges"]:
        if source in nodes and target in nodes:
            outgoing.setdefault(source, []).append((target, relation))
            incoming.setdefault(target, []).append((source, relation))

    def neighbors(key, direction, edge_type):
        relations = SD_EDGE_RELATIONS.get(edge_type, set())
        table = incoming if direction == "in" else outgoing
        for other, relation in table.get(key, []):
            if relation in relations:
                yield other, relation

    eids = [candidate]
    for hop in SD_BUTTON_CHAIN_HOPS[kind]:
        edge_type, direction, target_label = hop[0], hop[1], hop[2]
        depth = hop[3] if len(hop) > 3 else "1"
        limit = hop[4] if len(hop) > 4 else None
        strict = bool(hop[5]) if len(hop) > 5 else False
        if depth == "1..":
            reached = []
            seen = set(eids)
            queue = list(eids)
            while queue and len(reached) < 500:
                current = queue.pop(0)
                for nxt, _rel in neighbors(current, direction, edge_type):
                    if nxt in seen:
                        continue
                    if strict and _sd_target_label(nodes[nxt]) != target_label:
                        continue
                    seen.add(nxt)
                    reached.append(nxt)
                    queue.append(nxt)
            if not reached:
                return _button_chain_result([], [], kind, candidate, nodes, graph)
            eids.extend(x for x in reached if x not in eids)
        else:
            reached = []
            for current in eids:
                for nxt, _rel in neighbors(current, direction, edge_type):
                    if nxt in reached:
                        continue
                    if strict and _sd_target_label(nodes[nxt]) != target_label:
                        continue
                    reached.append(nxt)
            if limit is not None:
                reached = reached[:limit]
            fresh = [x for x in reached if x not in eids]
            if not fresh:
                return _button_chain_result([], [], kind, candidate, nodes, graph)
            eids.extend(fresh)
    return _button_chain_result(eids, [], kind, candidate, nodes, graph)


def _button_chain_result(eids, _unused, kind, start, nodes, graph):
    if not eids:
        return {"nodes": [], "edges": [], "total": 0, "truncated": False,
                "kind": kind, "broken": True, "reason": "no matching chain"}
    eid_set = set(eids)
    result_nodes = []
    for key in eids:
        node = nodes.get(key)
        if not node:
            continue
        label = _sd_label(node)
        result_nodes.append({
            "label": label,
            "id": node["key"],
            "key": node["key"],
            "kind": _plugin_kind(node),
            "excerpt": str(node.get("title") or "")[:200],
            "title": node.get("title") or "",
            "extra": {"detail": node.get("detail") or ""},
        })
    edges = []
    for source, target, relation in graph["edges"]:
        if source in eid_set and target in eid_set:
            edge_type = SD_RELATION_EDGE.get(relation)
            if not edge_type:
                continue
            edges.append({
                "source": source,
                "target": target,
                "type": edge_type,
                "extra": {"relation": relation},
            })
    return {
        "nodes": result_nodes,
        "edges": edges,
        "total": len(result_nodes),
        "truncated": len(result_nodes) >= 500,
        "kind": kind,
        "startNode": start,
        "broken": len(result_nodes) <= 1,
    }


CHAIN_KINDS = ("supports", "artifact", "task", "upstream")
CHAIN_RULES = {
    "supports": [
        ("in", {"支持", "依据", "引用文件"}),
        ("in", {"提取自", "题录来源"}),
        ("out", {"出自"}),
    ],
    "artifact": [
        ("out", {"引用文件", "引用证据", "引用成果", "证据快照", "收录证据",
                 "输入版本", "提取自", "下一版"}),
        ("in", {"形成"}),
    ],
    "task": [
        ("out", {"形成", "展开", "研究树", "记录", "关联实验", "搜索"}),
        ("in", {"下一版"}),
    ],
}


def chain_graph(state, node_id, kind="upstream", max_hops=24):
    from . import memory

    if kind in SD_BUTTON_CHAIN_HOPS:
        return button_chain_graph(state, node_id, kind, max_hops)
    if kind not in CHAIN_KINDS:
        return {"error": "bad_request", "code": "bad_request",
                "message": f"unknown chain kind: {kind}"}
    if not isinstance(node_id, str) or not node_id.strip() or len(node_id) > 160:
        return {"error": "invalid_node_id", "message": "节点编号无效。"}
    if type(max_hops) is not int or not 1 <= max_hops <= 32:
        return {"error": "invalid_max_hops", "message": "max_hops 必须在 1 到 32 之间。"}
    if kind == "upstream":
        traced = trace_graph(state, node_id, "ResearchGoal", max_hops)
        if "error" in traced:
            return traced
        nodes = [dict(item) for item in traced["chain"]]
        edges = []
        for previous, current in zip(nodes, nodes[1:]):
            edges.append([previous["id"], current["id"], current.get("via_edge", "")])
        return dict(node_id=node_id, kind=kind, nodes=nodes, edges=edges,
                    chain=nodes, broken=traced["broken"], truncated=traced["truncated"],
                    reason=traced.get("reason", ""), found=True)
    graph = memory.project(memory.snapshot(state))
    nodes = {node["key"]: node for node in graph["nodes"]}
    if node_id not in nodes:
        return {"error": "not_found", "message": "找不到起始节点。"}
    outgoing, incoming = {}, {}
    for source, target, relation in graph["edges"]:
        if source in nodes and target in nodes:
            outgoing.setdefault(source, []).append((target, relation))
            incoming.setdefault(target, []).append((source, relation))

    def shaped(key, via_edge=""):
        node = nodes[key]
        node_kind = node.get("kind") or ""
        return dict(id=key, key=key, kind=node_kind,
                    label=KIND_TO_LABEL.get(node_kind, node_kind or "Node"),
                    excerpt=str(node.get("title") or "")[:200], via_edge=via_edge)

    rules = CHAIN_RULES[kind]
    start = shaped(node_id)
    result_nodes = [start]
    result_edges = []
    seen = {node_id}
    queue = [(node_id, 0)]
    frontier_more = False
    while queue:
        current, depth = queue.pop(0)
        if depth >= max_hops:
            for direction, allowed in rules:
                table = incoming if direction == "in" else outgoing
                if any(neighbor not in seen and relation in allowed
                       for neighbor, relation in table.get(current, [])):
                    frontier_more = True
            continue
        for direction, allowed in rules:
            table = incoming if direction == "in" else outgoing
            for neighbor, relation in table.get(current, []):
                if neighbor in seen or relation not in allowed:
                    continue
                seen.add(neighbor)
                target = shaped(neighbor, relation)
                if direction == "in":
                    result_edges.append([neighbor, current, relation])
                else:
                    result_edges.append([current, neighbor, relation])
                result_nodes.append(target)
                queue.append((neighbor, depth + 1))
    found = len(result_nodes) > 1
    broken = not found
    reason = "" if found else "该节点没有匹配此链路类型的关系。"
    if frontier_more:
        truncated = True
        reason = "达到跳数上限，链路未走完。"
    else:
        truncated = False
    return dict(node_id=node_id, kind=kind, nodes=result_nodes, edges=result_edges,
                chain=result_nodes, broken=broken, truncated=truncated,
                reason=reason, found=True)


def chain_exists_tool(state, node_id, kinds):
    if not isinstance(kinds, list) or not 1 <= len(kinds) <= 8:
        return {"error": "invalid_kinds", "message": "kinds 必须是 1 到 8 个链路类型。"}
    result = {}
    for kind in kinds:
        if kind not in CHAIN_KINDS and kind not in SD_BUTTON_CHAIN_HOPS:
            return {"error": "bad_request", "code": "bad_request",
                    "message": f"unknown chain kind: {kind}"}
        # Existence is computed from the same walk semantics as get_chain.
        if kind in SD_BUTTON_CHAIN_HOPS:
            chain = button_chain_graph(state, node_id, kind, 24)
        else:
            chain = chain_graph(state, node_id, kind, 1)
        if "error" in chain:
            return chain
        if kind in SD_BUTTON_CHAIN_HOPS:
            result[kind] = len(chain.get("nodes") or []) > 1 or bool(chain.get("truncated"))
        else:
            result[kind] = not chain["broken"] or chain["truncated"]
    return {"node_id": node_id, "chains": result}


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
