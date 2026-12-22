"""Rebuild SD's local property graph from the session's immutable snapshots."""

import json
import math
import re
from pathlib import Path
from .sciencediscovery_memory_graph.local_graph import Graph
from .lab import digest, experiment_goal, receipt_title
from .report_refs import cited


def snapshot(state):
    """Expose graph inputs to the local MCP without draft code or model credentials."""
    data = {k: state[k] for k in ("branches", "versions", "memory_center",
                                  "memory_evidence", "memory_claims",
                                  "experiments") if k in state}
    d = state.get("design") or {}
    if d.get("step") and d.get("objective") and d.get("status") != "done":
        data["design"] = {k: d[k] for k in ("id", "ix", "status", "algorithm", "objective")
                          if k in d}
        anchor = d.get("link") or {}
        if anchor.get("tree") and anchor.get("node"):
            data["design"].update(objective=experiment_goal(d), tree=anchor["tree"], node=anchor["node"])
    return data


def project(state):
    g = Graph()
    nodes = {}

    def add(key, kind, title, detail=""):
        if key not in nodes:
            nodes[key] = g.create_node(
                [kind], dict(key=key, kind=kind, title=title, detail=detail)
            )
        return nodes[key]

    relationships = set()

    def link(a, b, t):
        triple = (a.props["key"], b.props["key"], t)
        if triple not in relationships:
            relationships.add(triple)
            g.create_rel(t, a, b, {})

    def publication(x):
        # A bare numeric id is not unique across bibliographic databases.
        identity = [x.get("source"), x["identifier"], x["url"]]
        doi = x.get("doi") or ""
        detail = " · ".join(dict.fromkeys(filter(None, [x.get("source"), x["identifier"], doi, x["url"]])))
        return add("p" + digest(json.dumps(identity)), "文献", x["title"], detail)

    def note(s):
        return add("e" + digest(s), "证据", s)

    def execution(version, result, job, tool):
        """Mirror a recorded invocation, never infer execution from the tool name."""
        source = {"local": "本地参数搜索", "project": "项目候选", "model": "模型生成"}
        method = "OpenEvolve" if job["method"] in ("open", "openevolve") else job["method"].upper()
        title = f"v{version['id']} · {method} · " + source.get(job.get("provider"), "实验运行")
        details = [tool["name"], "实验编号 " + job["id"]]
        if isinstance(job.get("calls"), int):
            details.append(f"模型调用 {job['calls']} 次")
        if job.get("runtimeVersion"):
            details.append("sdresearch " + job["runtimeVersion"])
        if tool.get("sha"):
            details.append("评分规则 " + tool["sha"])
        call = add("run-" + job["id"], "运行", title, "\n".join(details))
        link(call, result, "生成")
        # File digests are frozen at evaluation. Do not read mutable workspace
        # files or attribute one candidate's measurement to all submitted files.
        files = job.get("files") or {}
        if not files and "holdout" in job and job.get("sample"):
            files = {job["sample"]: (job.get("probe") or {}).get("sha")}
        for name, sha in files.items():
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                continue
            key = "input-" + digest(json.dumps([name, sha]))
            node = add(key, "输入文件", name, "实验时的 SHA-256\n" + sha)
            link(node, call, "登记输入")
        return call

    for i, b in enumerate(state["branches"]):
        n = add(
            "b" + str(i),
            "问题",
            f"{i + 1:02} · " + b["name"],
            "已剪枝" if b.get("pruned") else b.get("summary", ""),
        )
        if i:
            link(nodes["b" + str(b["parent"])], n, "展开")
        for s in b["notes"]:
            link(n, note(s), "记录")
    previous = None
    linked_sources = set()
    for v in state.get("versions", []):
        report = bool(v.get("file_claims")) or (v.get("stage") == "report" and not v.get("file"))
        references = list(cited(state, v)) if report else []
        cited_versions = {r["version"] for r in references if "version" in r}
        cited_notes = {r["label"] for r in references if r["kind"] == "evidence"}
        source_file = v.get("origin") != "llm_declared" and v.get("file") and v.get("source_mime")
        title = v["file"].rsplit("/", 1)[-1] if source_file else (
            "研究报告" if report else v.get("file") or receipt_title(v) or v["path"][-1]
        )
        n = add(
            "v" + str(v["id"]),
            "来源文件" if source_file else "成果",
            f"v{v['id']} · " + title,
            v["time"] + " · " + v["sha"] + "\n" + v["text"][:360],
        )
        if source_file:
            n.props["detail"] = v["file"] + "\n" + n.props["detail"]
        if report and v.get("reference_schema") == 1 and not v.get("cut") and digest(v["text"]) == v["sha"]:
            n.props["referenceCount"] = len(references)
        link(nodes["b" + str(v["branch"])], n, "形成")
        if isinstance(v.get("origin"), dict):
            origin = v["origin"]
            link(
                add(
                    "s" + origin["sha"],
                    "会话",
                    origin["title"],
                    origin["time"] + " · " + origin["session"] + " · " + origin["sha"],
                ),
                n,
                "接续成果",
            )
        if previous:
            link(previous, n, "下一版")
        previous = n
        if v.get("restored_from") and "v" + str(v["restored_from"]) in nodes:
            link(n, nodes["v" + str(v["restored_from"])], "恢复自")
        for i, s in enumerate(v["sources"], 1):
            link(n, note(s), "引用证据" if f"evidence{i}" in cited_notes else "证据快照")
        for i, claim in enumerate(v.get("claims", []), 1):
            evidence = v["sources"][claim["source"] - 1]
            if digest(evidence) != claim["sha"]:
                continue
            c = add(
                f"claim{v['id']}-{i}",
                "主张",
                claim["text"],
                f"v{v['id']} · 证据 {claim['source']} · 用户标注，待核查",
            )
            link(c, n, "出自")
            link(note(evidence), c, "依据标注")
        resolved = {ref["label"]: ref["version"] for ref in references if "version" in ref}
        for index, claim in enumerate(v.get("file_claims", [])):
            if not all(label in resolved for label in claim["aliases"]):
                continue
            c = add(f"fileclaim{v['id']}-{index}", "主张", claim["text"], "模型声明 · 待核查")
            link(c, n, "出自")
            for label in claim["aliases"]:
                link(nodes["v" + str(resolved[label])], c, "引用文件")
        if v.get("file_input"):
            f = v["file_input"]
            link(add("f" + f["sha"], "输入文件", f["path"], f["sha"]), n, "分析输入")
        for vref in v.get("inputs", []) + (
            [v["reviewed"]] if v.get("reviewed") else []
        ):
            prior = nodes.get("v" + str(vref["id"]))
            if prior:
                if vref["id"] in cited_versions:
                    link(n, prior, "引用文件" if vref.get("sourcefile") else "引用成果")
                else:
                    link(n, prior, "输入文件" if vref.get("sourcefile") else "输入版本")
        for x in v.get("citations", []):
            src = (x["identifier"] + " · " + x["title"])[:280]
            if src in v["sources"]:
                paper = publication(x)
                if src not in linked_sources:
                    linked_sources.add(src)
                    link(paper, note(src), "题录来源")
            link(n, publication(x), "收录证据")
        for x in v.get("literature", {}).get("rows", []):
            link(n, publication(x), "检索到")
        job = v.get("judgment") or {}
        call = None
        for t in v.get("tools", []):
            if (t["name"] == "mcp_sdresearch_evolve_run" and job.get("id")
                    and t.get("id") == job["id"] and t.get("sha") == job.get("scorecard")):
                call = execution(v, n, job, t)
            else:
                link(n, add("t" + t["name"], "工具", t["name"]), "调用记录")
        if v.get("model") and job.get("provider") not in ("local", "project"):
            link(call or n, add("m" + v["model"], "模型", v["model"]), "模型")
        research = v.get("idea")
        if research:
            for x in research.get("results", []):
                hypothesis = add(
                    "h" + research["id"] + "-" + x["id"],
                    "假设",
                    x["hypothesis"],
                    str(x["score"]) + " · " + x["stages"]["aggregate"]["text"][:450],
                )
                link(n, hypothesis, "评估")
                for spec in research["assessors"]:
                    score = x["stages"][spec["id"]]
                    link(
                        hypothesis,
                        add(
                            "a" + research["id"] + "-" + x["id"] + spec["id"],
                            "评审",
                            spec["label"] + " · " + str(score["score"]),
                            score["text"][:450],
                        ),
                        "权重 " + str(round(spec["weight"] * 100)) + "%",
                    )
        if job:
            method = "OpenEvolve" if job["method"] in ("open", "openevolve") else job["method"].upper()
            anchor = (job.get("link") or {}).get("number")
            n.props["experiment"] = method + (f" · 节点 {anchor}" if anchor else "")
            if job.get("objective"):
                n.props["goal"] = experiment_goal(job)[:900]
            test = job.get("test")
            if (job.get("metric") and isinstance(test, (list, tuple)) and len(test) == 2
                    and all(isinstance(x, (float, int)) for x in test)):
                n.props["measurement"] = f"留出 {job['metric']}  {test[0]:.6g} → {test[1]:.6g}"
            if job.get("link"):
                key = "h" + job["link"]["tree"] + "-" + job["link"]["node"]
                link(add(key, "假设", job["link"]["hypothesis"]), n, "实测")
            prefix = "j" + job["id"]
            for x in job["nodes"]:
                label = "基线" if x["index"] == 0 else f"候选 #{x['index']}"
                measured = x.get("gateValue", x.get("probeValue"))
                if isinstance(measured, (float, int)) and job.get("metric"):
                    label += f" · {job['metric']} {measured:.6g}"
                elif isinstance(x.get("score"), (float, int)):
                    label += f" · 得分 {x['score']:.6g}"
                c = add(
                    prefix + str(x["index"]), "演化", label,
                    f"{method} · 得分 {x['score']}\nSHA-256 {x['sha']}",
                )
                if call and x["index"] == 0:
                    link(call, c, "起始方案")
                if x["index"] == job["winner"]:
                    link(n, c, "优选")
                if x.get("parent") is not None and prefix + str(x["parent"]) in nodes:
                    link(nodes[prefix + str(x["parent"])], c, "变异")
    # Current working material can exist before a result has been published.
    # Link by actual IDs, preserving the historical scores and source snapshots.
    for i, branch in enumerate(state["branches"]):
        root = nodes[f"b{i}"]
        # A citation saved after publication belongs to the live note. Do not
        # retroactively attach it to an earlier report's frozen source list.
        for entry in branch["notes"]:
            citation = branch.get("citations", {}).get(entry)
            if (citation and all(citation.get(k) for k in ("identifier", "url", "title"))
                    and entry == (citation["identifier"] + " · " + citation["title"])[:280]):
                link(publication(citation), note(entry), "题录来源")
        for item in (branch.get("papers") or {}).get("rows", []):
            if all(item.get(k) for k in ("identifier", "url", "title")):
                link(root, publication(item), "检索到")
        study = branch.get("research") or {}
        if study.get("id"):
            prefix = "h" + study["id"] + "-"
            items = [x for x in study.get("nodes", []) if x.get("id") and x.get("hypothesis")]
            numbers = {x["id"]: i for i,x in enumerate(study.get("nodes", []),1) if x.get("id")}
            for x in items:
                kind = "方向" if x.get("kind") == "direction" else "假设"
                detail = x.get("insight") or x.get("rationale") or ""
                entry = add(prefix + x["id"], kind, x["hypothesis"], str(detail)[:450])
                entry.props["treeNumber"] = numbers[x["id"]]
                if kind == "假设":
                    # Never promote an in-flight or inherited search score to a final review.
                    score = x.get("score")
                    if (x.get("status") == "done" and type(score) in (float, int)
                            and 1 <= score <= 10 and math.isfinite(score)):
                        entry.props["reviewScore"] = score
                    stages = x.get("stages") or {}
                    roles = (study.get("template") or {}).get("assessors") or []
                    if roles:
                        entry.props["reviews"] = sum(r["id"] in stages for r in roles)
                        entry.props["reviewTotal"] = len(roles)
            for x in items:
                parent = nodes.get(prefix + (x.get("parentId") or ""))
                link(parent or root, nodes[prefix + x["id"]], "展开" if parent else "研究树")
            # Only frozen citations went to the research engine. A later
            # search or a current note cannot establish that attribution.
            direction = nodes.get(prefix + "ROOT")
            if direction:
                try:
                    frozen = json.loads(study.get("materials") or "{}")
                except (ValueError, TypeError):
                    frozen = {}
                citations = frozen.get("citations") if isinstance(frozen, dict) else None
                for paper in citations if isinstance(citations, list) else ():
                    if isinstance(paper, dict) and all(
                        isinstance(paper.get(k), str) and paper[k] for k in ("identifier", "url", "title")
                    ):
                        link(publication(paper), direction, "研究材料")
    d = state.get("design") or {}
    labels = {"design": "设计中", "checking": "验证中", "running": "运行中",
              "failed": "未完成", "cancelled": "已取消"}
    owner = nodes.get("b" + str(d.get("ix", 0)))
    if owner and d.get("objective") and d.get("id") and d.get("status") in labels:
        method = "OpenEvolve" if d.get("algorithm") == "openevolve" else "PUCT"
        draft = add("draft-" + d["id"], "实验", d["objective"][:240],
                    method + " · " + labels[d["status"]])
        link(owner, draft, "实验设计")
        if d.get("tree") and d.get("node"):
            source = nodes.get(f"h{d['tree']}-{d['node']}")
            if source:
                link(source, draft, "关联实验")
    for item in state.get("memory_evidence", []) or []:
        if not isinstance(item, dict) or item.get("deleted") or not item.get("id"):
            continue
        detail = " · ".join(filter(None, (
            item.get("source_label"), item.get("locator"),
        )))
        node = add(item["id"], "证据", str(item.get("text") or "")[:120], detail)
        if item.get("source_kind") == "source_file":
            for version in state.get("versions", []):
                if (isinstance(version, dict)
                        and version.get("upload_id") == item.get("source_id")
                        and "v" + str(version.get("id")) in nodes):
                    link(nodes["v" + str(version["id"])], node, "提取自")
                    break
    for item in state.get("memory_claims", []) or []:
        if not isinstance(item, dict) or item.get("deleted") or not item.get("id"):
            continue
        claim = add(item["id"], "主张", str(item.get("text") or "")[:160],
                    "模型声明 · " + str(item.get("claim_type") or "claim"))
        if item.get("report_version") is not None:
            report_key = "v" + str(item["report_version"])
            if report_key in nodes:
                link(claim, nodes[report_key], "出自")
        for cite in (item.get("cites") or {}).values():
            if not isinstance(cite, dict):
                continue
            target = cite.get("id")
            if isinstance(target, str) and target.startswith("version-"):
                target = "v" + target.split("-", 1)[1]
            if target in nodes and target != item["id"]:
                link(nodes[target], claim, "支持")
    projected_jobs = set()
    for version in state.get("versions", []):
        job = version.get("judgment") if isinstance(version, dict) else None
        if isinstance(job, dict) and job.get("id"):
            projected_jobs.add(job["id"])
    search_jobs = []
    for job in state.get("experiments", []) or []:
        if isinstance(job, dict) and job.get("id"):
            search_jobs.append(job)
    for branch in state.get("branches", []) or []:
        run = branch.get("run") if isinstance(branch, dict) else None
        if isinstance(run, dict):
            for job in run.get("judged") or []:
                if isinstance(job, dict) and job.get("id"):
                    search_jobs.append(job)
    for job in search_jobs:
        job_id = str(job["id"])
        if job_id in projected_jobs:
            continue
        projected_jobs.add(job_id)
        method = "OpenEvolve" if job.get("method") in ("open", "openevolve") else str(job.get("method") or "Evolve").upper()
        metric = str(job.get("metric") or "")
        job_nodes = [x for x in (job.get("nodes") or []) if isinstance(x, dict)]
        winner = job.get("winner")
        count = max(0, len(job_nodes) - 1)
        title = f"{method} · {metric}" if metric else method
        title += f" · {count} 候选"
        if isinstance(winner, int):
            title += f" · 优选 #{winner}"
        search = add(
            "es-" + job_id, "搜索", title,
            " · ".join(filter(None, (str(job.get("objective") or "")[:120],
                                      "评分规则 " + str(job.get("scorecard") or ""),
                                      "实验编号 " + job_id))),
        )
        owner = nodes.get("b" + str(job.get("ix", 0)))
        if owner:
            link(owner, search, "搜索")
        anchor = job.get("link") or {}
        if anchor.get("tree") and anchor.get("node"):
            source = nodes.get(f"h{anchor.get('tree')}-{anchor.get('node')}")
            if source:
                link(source, search, "关联实验")
        for item in job_nodes:
            index = item.get("index")
            if type(index) is not int or index < 0 or index > 1000:
                continue
            label = "基线" if index == 0 else f"候选 #{index}"
            measured = item.get("gateValue", item.get("probeValue"))
            score = item.get("score")
            if isinstance(measured, (int, float)) and metric:
                label += f" · {metric} {measured:.6g}"
            elif isinstance(score, (int, float)):
                label += f" · 得分 {score:.6g}"
            if index == winner:
                label += " · 优选"
            detail = f"{method} · SHA-256 {item.get('sha', '')}"
            if item.get("parent") is not None:
                detail += f" · 变异自 #{item.get('parent')}"
            node = add(f"es-{job_id}-{index}", "演化", label, detail)
            link(search, node, "候选")
            if index == winner:
                link(search, node, "优选")
            parent = item.get("parent")
            if type(parent) is int:
                parent_key = f"es-{job_id}-{parent}"
                if parent_key in nodes:
                    link(nodes[parent_key], node, "变异")
    return dict(
        nodes=[n.props for n in nodes.values()],
        edges=[
            [g.nodes[r.src].props["key"], g.nodes[r.dst].props["key"], r.type]
            for r in g.rels.values()
        ],
        focus=state.get("memory_center", "b0"),
    )


def presentation(state, graph):
    # Do not include backend tokens, private errors, or conversation IDs.
    view = dict(graph, scope=[state.get("reader"), state.get("active")])
    if state.get("reader") == "@memory" and state.get("idea_live"):
        view["studying"] = True
    return json.dumps(view, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")


def html(state, graph=None):
    """Self-contained document for standalone layout tests."""
    data = presentation(state, graph if graph is not None else project(state))
    assets = Path(__file__).with_name("assets")
    shell = (assets / "memory.html").read_text(encoding="utf-8")
    return (shell.replace("'self'", "'unsafe-inline'")
            .replace('<link rel="stylesheet" href="memory.css">',
                     "<style>" + (assets / "memory.css").read_text(encoding="utf-8") + "</style>")
            .replace('<script src="memory.js"></script>',
                     "<script>" + (assets / "memory.js").read_text(encoding="utf-8") +
                     "\nupdateGraph(" + data + ")</script>"))


async def publish(ops, data):
    """Stable session-scoped viewer, one immutable resource per graph revision."""
    from . import diagram

    shell = await ops.ui.asset_url("memory.html")
    # WorkSwarm reserves fragment changes for same-document navigation.
    # Only a host-generated resource handle appears in the URL, never graph text.
    payload = "receiveGraph(" + json.dumps(data, ensure_ascii=False) + ");"
    _, resource = await diagram.publish_html(ops, "", {"sd-memory-data.js": payload})
    return shell + "#" + resource, resource


def same_graph(left, right):
    """Compare visible content, independent of navigation focus or backend version."""
    return all(left[k] == right[k] for k in ("nodes", "edges"))


def merge(graph, sessions):
    """Join explicitly saved studies by exact source/evidence, never fuzzy names."""
    nodes = {n["key"]: n for n in graph["nodes"]}
    edges = list(graph["edges"])
    root = "saved-studies"
    nodes[root] = dict(key=root, title="已保存的研究", kind="项目",
                       detail="只包括当前范围内显式保存的研究快照和当前会话。")
    edges.append([root, "b0", "当前会话"])
    for token, label, other in sessions:
        prefix = token + "/"
        keys = {}
        for node in other["nodes"]:
            old = node["key"]
            key = old if node["kind"] in ("文献", "证据") else prefix + old
            keys[old] = key
            copy = dict(node, key=key)
            if key != old:
                copy["title"] = label + " · " + copy["title"]
            nodes.setdefault(key, copy)
        nodes[prefix] = dict(key=prefix, kind="快照", title=label, detail="手动保存")
        edges.extend([[root, prefix, "接续记录"], [prefix, keys["b0"], "研究问题"]])
        edges.extend([keys[a], keys[b], rel] for a, b, rel in other["edges"] if a in keys and b in keys)
    unique = [list(edge) for edge in dict.fromkeys(map(tuple, edges))]
    return dict(nodes=list(nodes.values()), edges=unique, focus=root)
