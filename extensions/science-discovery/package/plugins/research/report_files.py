"""Freeze selected text or explicitly requested, verified host deliveries."""
import asyncio
import mimetypes
import os
from pathlib import Path
import re
import stat
import uuid

from . import continuity, lab


FORMATS = {".txt", ".csv", ".tsv", ".md", ".json", ".jsonl", ".log", ".tex"}


def uploaded_text(base, sid, filename):
    """Pin directory descriptors from the host's local upload store down."""
    if (not re.fullmatch(r"web_[A-Za-z0-9_-]{1,160}", sid)
            or filename.startswith(".") or not filename or len(filename) > 255
            or re.search(r"[/\\:\x00-\x1f\x7f]", filename)
            or Path(filename).suffix.lower() not in FORMATS):
        raise ValueError
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        raise OSError
    flags = os.O_RDONLY | os.O_NOFOLLOW
    directory = flags | os.O_DIRECTORY
    fd = os.open(base, directory)
    try:
        for part in (sid, "uploads"):
            child = os.open(part, directory, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(os.open(filename, flags | os.O_NONBLOCK, dir_fd=fd), "rb") as src:
            before = os.fstat(src.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                    or not 0 < before.st_size <= 200_000):
                raise ValueError
            raw = src.read(200_001)
            after = os.fstat(src.fileno())
            if len(raw) != before.st_size or before.st_mtime_ns != after.st_mtime_ns:
                raise ValueError
            return raw.decode("utf-8-sig")
    finally:
        os.close(fd)


def local_upload(ctx, name):
    from jiuwenswarm.common.utils import get_agent_sessions_dir
    from jiuwenswarm.server.runtime.session.session_metadata import get_session_metadata

    sid = ctx.session_id
    if not re.fullmatch(r"web_[A-Za-z0-9_-]{1,160}", sid):
        raise ValueError
    meta = get_session_metadata(sid, enable_writeback=False)
    if not meta or meta.get("user_id") != "" or ctx.metadata.get("team_name"):
        raise ValueError
    continuity.domain(meta, ctx)
    return uploaded_text(get_agent_sessions_dir(), sid, name)


def save_text(state, path, content, mime, turn, trace=None):
    if (not content.strip() or len(content) > 50000 or "\0" in content
            or continuity.forbidden(content)):
        return False
    if any(v["turn"] == turn for v in state.get("versions", [])):
        return False
    lab.save(state, turn, content, trace=trace, source=path)
    v = state["versions"][-1]
    v["source_mime"] = mime or mimetypes.guess_type(path)[0] or "text/plain"
    return True


def freeze(state, path, content, mime=None):
    if not save_text(state, path, content, mime, "file-" + uuid.uuid4().hex):
        return "没有保存。请确认文件为非空 UTF-8 文本，不超过 5 万字且不含敏感凭据。"
    v = state["versions"][-1]
    state.update(page="versions", detail="read", version=v["id"])
    return (f"已保存文件快照 v{v['id']}。可发送「研究报告：根据刚才的文件写摘要并标注来源」。"
            "写报告时可引用本分支最近三个版本。")


async def pin_upload(ops, state, name):
    try:
        value = await asyncio.to_thread(local_upload, ops.session_context, name)
    except (OSError, ValueError, RuntimeError, ImportError, TypeError):
        return ("未保存文件。请先在本会话上传 TXT、CSV、TSV、Markdown 或 JSON 文本，"
                "再单独发送「引用上传文件：文件名」。也可在「科研笔记 → 预览」选择工作区文本并点「保存快照」。")
    return freeze(state, "uploads/" + name, value)


ALIAS = re.compile(r"\[((?:sourcefile|artifact)\d+)\]")


def inherited(previous, text):
    """Keep a re-declared report's old aliases that are still named in its body.

    Aligned with SD ProvenanceRecorder.declareWorkspaceArtifact: a report writer
    may redeclare the same logical report without repeating declare_claim; old
    chip references whose alias still appears in the revised text stay bound.
    """
    if (not isinstance(previous, dict) or not previous.get("file_claims")
            or not previous.get("inputs")):
        return None
    tokens = set(ALIAS.findall(text or ""))
    inputs = [
        dict(item) for item in previous.get("inputs", [])
        if isinstance(item, dict)
        and isinstance(item.get("alias"), str)
        and item["alias"] in tokens
    ]
    if not inputs:
        return None
    aliases = {item["alias"] for item in inputs}
    # SD keeps every old reference whose alias still appears in the revised
    # body; a newly written alias is simply left unresolved (the outer layer
    # reports missing chips) rather than discarding the old inherited refs.
    claims = []
    for claim in previous.get("file_claims", []):
        if not isinstance(claim, dict):
            continue
        kept = [a for a in (claim.get("aliases") or []) if a in aliases]
        if kept:
            claims.append(dict(claim, aliases=kept))
    if not claims:
        return None
    return dict(file_claims=claims, inputs=inputs, reference_schema=1,
                sources=[], citations=[])


async def declare(host, ops, turn, args):
    """Publish an immutable text snapshot to the current SD session only."""
    from . import output_files, programs, recovery
    from .extension import STATE, unpack

    sid = host.sid(ops)
    request = turn.get("request_id")

    def active():
        return (host.sid(ops) == sid and host.inflight.get(sid) is turn
                and request and turn.get("request_id") == request and turn.get("user_query")
                and not any(turn.get(k) for k in (
                    "exited", "lookup_only", "brief", "conversation_only", "native_search", "local_reply"
                )))

    if not active():
        return dict(error="inactive_tool_context")
    path = args.get("path")
    if (set(args) - {"path", "name", "artifact_id", "base_version_id", "call_goal"}
            or not isinstance(path, str) or not path or path.strip() != path
            or Path(path).is_absolute() or output_files.relative(path, "/") != path
            or Path(path).suffix.lower() not in FORMATS
            or args.get("name", Path(path).name) != Path(path).name):
        return dict(error="请指定当前工作区内的相对文本文件路径，name 应与文件名一致。")
    check = await ops.tool.check("read_file", {"file_path": path})
    if check.decision != "allow":
        return dict(error="host_permission_required" if check.decision == "ask" else "host_denied")
    if not active():
        return dict(error="inactive_tool_context")
    reply = await ops.session.read_file(path=path)
    raw = await programs.workspace_bytes(ops, path, 200_000, reply=reply)
    if not active():
        return dict(error="inactive_tool_context")
    text = raw.decode("utf-8")
    snap = await recovery.get(ops, STATE)
    if not active():
        return dict(error="inactive_tool_context")
    state = unpack(snap)
    versions = [v for v in state.get("versions", []) if v.get("file") == path
                and v["branch"] == state["active"] and v["stage"] == state["mode"]]
    latest = versions[-1] if versions else None
    ids = (args.get("artifact_id"), args.get("base_version_id"))
    # A trimmed history may no longer include the first snapshot of this file.
    group = next((v["artifact_root"] for v in versions if v.get("artifact_root")), None)
    if versions and not group:
        group = versions[0]["id"]
    expected = (f"result-{group}", f"version-{latest['id']}") if latest else None
    if ids != (None, None) and ids != expected:
        return dict(error="成果或基准版本不匹配，请核对当前会话中的最新版本。")
    digest = lab.digest(text)
    if latest and latest["sha"] == digest and latest["text"] == text:
        return dict(artifact_id=expected[0], version_id=expected[1], path=path, sha256=digest, unchanged=True)
    if latest and ids != expected:
        return dict(error="同名成果已存在。确认需要修订后请同时提供两个版本参数。",
                    artifact_id=expected[0], base_version_id=expected[1])
    key = "delivery-" + lab.digest(request + "\0" + path)
    from . import source_claims
    try:
        attached = source_claims.attach(state, turn, sid, text)
    except ValueError as error:
        return dict(error=str(error))
    if not attached and latest:
        attached = inherited(latest, text)
    if not save_text(state, path, text, reply["file"].get("mimeType"), key, list(turn.get("trace", ()))):
        return dict(error="未登记。请检查重复提交、敏感信息、空文件或超过 5 万字的正文。")
    version = state["versions"][-1]
    origin_meta = {"declaredPath": path}
    if args.get("base_version_id"):
        origin_meta["baseVersionId"] = args["base_version_id"]
    version.update(origin="llm_declared", request_id=request,
                   artifact_root=group or version["id"], origin_meta=origin_meta)
    if attached:
        version.update(attached)
        from .report_refs import cited
        if {x["label"] for x in cited(state, version)} != {i["alias"] for i in version["inputs"]}:
            return dict(error="citation_not_resolved")
    # SD ScientificArtifactVersion compatibility metadata. The plugin stores
    # immutable snapshots in the session state rather than a host CAS catalog,
    # so these fields are derived from the frozen inputs actually attached to
    # this declaration. Execution snapshots are still host-blocked; the
    # declaration-time input list is the authoritative plugin-side lineage.
    input_ids = []
    for item in list(version.get("inputs") or []) + (
            [version["reviewed"]] if isinstance(version.get("reviewed"), dict) else []):
        if isinstance(item, dict) and type(item.get("id")) is int:
            ref = "version-" + str(item["id"])
            if ref not in input_ids:
                input_ids.append(ref)
    version["inputArtifactVersionIds"] = input_ids
    version["sourcePath"] = path
    version["mediaType"] = version.get("source_mime") or "text/markdown"
    if args.get("base_version_id"):
        version["baseVersionId"] = args["base_version_id"]
    from .report_refs import reader
    view = reader(state, version) or {}
    known = {ref.get("label") for ref in view.get("references", [])
             if isinstance(ref, dict) and not ref.get("error")}
    tokens = set(re.findall(r"\[((?:sourcefile|artifact|evidence)\d+)\]", text))
    missing = sorted(tokens - known)
    await recovery.put(ops, STATE, state, expected_version=snap.version)
    turn.pop("file_claims", None)
    turn.setdefault("delivered", []).append(path)
    result = dict(artifact_id=expected[0] if latest else f"result-{version['id']}",
                  version_id=f"version-{version['id']}", path=path, sha256=digest, unchanged=False)
    if missing:
        result["missing_aliases"] = missing
        result["instruction"] = (
            "报告正文包含未解析的引用别名 " + "、".join("[" + a + "]" for a in missing) +
            "；请先 declare_claim 绑定这些别名，再重新调用 declare_artifact 声明成果。"
        )
    return result
