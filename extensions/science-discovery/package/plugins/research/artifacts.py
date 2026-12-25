"""Model-proposed files stay in the session. Export is always initiated by the reader."""

import json, math, re
from pathlib import Path
from . import lab

FENCE = re.compile(
    r"(?m)^[ \t]*(`{3,}|~{3,})[ \t]*([^\r\n]*)\r?\n(.*?)^[ \t]*\1[ \t]*\r?$", re.S
)
MAX_FILE = 96000
MAX_CODE = 12000


def safe_name(name, ext):
    stem = re.split(r"[/\\]", str(name))[-1].strip()
    if not re.fullmatch(
        r"[a-zA-Z0-9一-龥][a-zA-Z0-9一-龥_-]{0,62}\." + ext, stem, re.I
    ) or re.match(r"^(?:com\d|lpt\d|aux|con|prn|nul)\.", stem, re.I):
        return "structure.pdb" if ext == "pdb" else "calculation.py"
    return stem


def pdb(text, name="structure.pdb"):
    if not isinstance(text, str) or len(text) > MAX_FILE:
        return
    text = text.replace("\r\n", "\n").strip("\n") + "\n"
    if not re.fullmatch(r"[\x20-\x7e\n]+", text) or len(text) > MAX_FILE:
        return
    count = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        if not re.fullmatch(r"[A-Z0-9]{2,6}", line[:6].strip()) or len(line) > 180:
            return
        if line.startswith(("ATOM  ", "HETATM")):
            try:
                if (
                    len(line) < 54
                    or not line[12:16].strip()
                    or not all(
                        math.isfinite(float(line[i : i + 8])) for i in (30, 38, 46)
                    )
                ):
                    return
                int(line[6:11])
            except (ValueError, OverflowError):
                return
            count += 1
    if not count:
        return
    return dict(ext="pdb", name=safe_name(name, "pdb"), body=text, atoms=count)


def extract(answer, allow_python=True):
    if not isinstance(answer, str) or len(answer) > 300000:
        return []
    out = []
    for _, info, src in FENCE.findall(answer):
        lang = info.strip().lower()
        item = None
        if lang in ("pdb", "text", "plaintext", "txt", "") or lang.endswith(".pdb"):
            item = pdb(src, info.strip())
        elif (
            allow_python
            and lang in ("py", "python", "python3")
            and 0 < len(src.strip())
            and len(src.encode()) <= MAX_CODE
        ):
            item = dict(ext="py", name="calculation.py", body=src)
        if item and item["body"] not in [x["body"] for x in out]:
            out.append(item)
        if len(out) == 3:
            break
    if not out:
        item = pdb(answer)
        if item:
            out.append(item)
    return out


def proposed(call):
    if call.tool_name not in ("write_file", "tool_call"):
        return
    try:
        args = (
            json.loads(call.arguments)
            if isinstance(call.arguments, str)
            else call.arguments
        )
        if call.tool_name == "tool_call":
            if args["name"] != "write_file":
                return
            args = args["args"]
        name = args.get("file_path") or args.get("path")
        if isinstance(name, str) and name.lower().endswith(".pdb"):
            return pdb(args["content"], name)
    except (ValueError, KeyError, AttributeError, TypeError):
        return


def save(state, turn, request, items, model=None, trace=None):
    if not request or not items:
        return []
    stored = []
    for i, item in enumerate(items[:3]):
        key = turn + "-sd-file-" + str(i)
        if any(v["turn"] == key for v in state.get("versions", [])):
            continue
        body = item["body"]
        lab.save(
            state,
            key,
            body,
            model=model,
            source=item["name"],
            trace=trace,
            collect=False,
        )
        v = state["versions"][-1]
        v.update(
            text=body,
            cut=False,
            artifact=item["ext"],
            artifact_request=request,
            atoms=item.get("atoms"),
        )
        stored.append(v)
    return stored


def for_reply(s, req):
    return [
        v
        for v in s.get("versions", [])
        if req
        and v.get("artifact_request") == req
        and v.get("artifact") in ("pdb", "py")
    ]


# Display-only grouping close to SD Desktop's artifact list. Host CAS and the
# Project catalog are unavailable here, so these groups are derived from the
# session's immutable snapshots; they never replace the stored version ids.
STAGE_NAMES = {
    "tree": "研究树",
    "evolve": "演化结果",
    "literature": "文献综述",
    "design": "实验设计",
    "analysis": "数据分析",
    "review": "证据复核",
    "report": "研究报告",
}

KIND_LABELS = {
    "report": "报告",
    "markdown": "Markdown",
    "figure": "图表",
    "dataset": "数据集",
    "structure": "结构",
    "notebook": "Notebook",
    "html": "HTML",
    "latex": "LaTeX",
    "json": "JSON",
    "script": "脚本",
    "other": "文件",
}

SUFFIX_KINDS = {
    ".csv": "dataset", ".tsv": "dataset", ".xlsx": "dataset", ".xls": "dataset",
    ".json": "json", ".ipynb": "notebook", ".html": "html", ".htm": "html",
    ".tex": "latex", ".md": "markdown", ".markdown": "markdown",
    ".py": "script", ".pdb": "structure", ".cif": "structure",
    ".png": "figure", ".jpg": "figure", ".jpeg": "figure", ".svg": "figure",
}


def artifact_kind(v):
    if v.get("artifact") == "pdb":
        return "structure"
    if v.get("artifact") == "py":
        return "script"
    suffix = Path(str(v.get("file") or "")).suffix.lower()
    if suffix in SUFFIX_KINDS:
        return SUFFIX_KINDS[suffix]
    if v.get("stage") == "report" or suffix in (".md", ".markdown"):
        return "report"
    return "other"


def artifact_id(v):
    """Stable identity of one artifact inside the current session."""
    if v.get("artifact_root"):
        return "artifact-" + str(v["artifact_root"])
    if v.get("file"):
        return "file-" + str(v["file"])
    return "answer-" + str(v.get("branch", 0)) + "-" + str(v.get("stage") or "chat")


def artifact_name(v):
    file = v.get("file")
    if file:
        source = v.get("sourcePath") or (v.get("origin_meta") or {}).get("declaredPath") or file
        return Path(str(source)).name or Path(str(file)).name
    label = STAGE_NAMES.get(v.get("stage"), "会话成果")
    path = v.get("path") or []
    return " · ".join([str(x) for x in path[-1:]] + [label])


def artifact_size(v):
    text = v.get("text")
    return len(text.encode()) if isinstance(text, str) else 0


def artifact_description(v):
    path = v.get("sourcePath") or (v.get("origin_meta") or {}).get("declaredPath") or v.get("file")
    return str(path) if path else "会话正文快照"


def groups(versions):
    """One group per artifact, newest artifact first; versions stay ascending."""
    buckets = {}
    for v in versions or []:
        if not isinstance(v, dict) or type(v.get("id")) is not int:
            continue
        buckets.setdefault(artifact_id(v), []).append(v)
    result = []
    for key, items in buckets.items():
        items.sort(key=lambda item: item["id"])
        latest = items[-1]
        result.append({
            "id": key,
            "name": artifact_name(latest),
            "kind": artifact_kind(latest),
            "description": artifact_description(latest),
            "versions": items,
            "latest": latest,
        })
    result.sort(key=lambda group: group["latest"]["id"], reverse=True)
    return result
