"""Local Quick checks. A background job never retains a WorkSwarm capability."""
import json
import logging
from pathlib import Path
import re
import threading
import time
import uuid

from . import lab, recovery, report_refs

QUIET = 60
_lock = threading.Lock()
_pending = set()


def receipt(turn, call_id, text):
    try:
        result = json.loads(text)
    except (ValueError, TypeError):
        return
    if (isinstance(result, dict) and result.get("unchanged") is False
            and isinstance(call_id, str) and 0 < len(call_id) <= 160
            and isinstance(result.get("version_id"), str)):
        turn.setdefault("published", {})[result["version_id"]] = (
            call_id, result.get("path"), result.get("sha256"), time.time()
        )


def admit(state, declared, turn):
    if state.get("automaticReviewEnabled") is not True:
        return []
    jobs = []
    for v in declared:
        ident = "version-" + str(v["id"])
        match = turn.get("published", {}).get(ident)
        if (not match or v.get("quick_task") or Path(v["file"]).suffix.lower() not in (".md", ".markdown")
                or match[1:3] != (v["file"], v["sha"]) or lab.digest(v["text"]) != v["sha"]):
            continue
        v["quick_task"] = dict(
            id=uuid.uuid4().hex, toolCallId=match[0], artifactVersionId=ident,
            artifactContentHash=v["sha"], sourceRunId=v["request_id"],
            reviewLevel="quick", origin="artifact_registered", status="queued",
            createdAt=match[3], dueAt=match[3] + QUIET, reviewIds=[])
        jobs.append(v)
    return jobs


def scholarly_citations(text):
    """Offline recognizable citation identifiers (DOI/PMID/PMCID/author-year)."""
    found = []
    for match in re.finditer(r"""(?i)(?<![\w/])(10\.\d{4,9}/[^\s\]\[()<>"']+)""", text):
        value = match.group(1).rstrip(".,;:")
        if value not in found:
            found.append("doi:" + value)
    for match in re.finditer(r"""(?i)\bPMID[:：]?\s*(\d{4,9})\b""", text):
        value = "pmid:" + match.group(1)
        if value not in found:
            found.append(value)
    for match in re.finditer(r"""\b(PMC\d{4,10})\b""", text, re.I):
        value = "pmcid:" + match.group(1).lower()
        if value not in found:
            found.append(value)
    for match in re.finditer(
            r"""\(([A-Z][A-Za-z'\-]+)(?:\s+et\s+al\.?)?,\s*((?:19|20)\d{2})\)""", text):
        value = "author-year:" + match.group(1).lower() + " " + match.group(2)
        if value not in found:
            found.append(value)
    return found


def check(task, filename, body, resolved):
    """Inspect frozen bytes only. Never open links, execute content or infer factual accuracy."""
    if lab.digest(body) != task["artifactContentHash"]:
        raise ValueError("snapshot changed")
    plain = re.sub(r"(?ms)^(?:```|~~~).*?^(?:```|~~~).*?$|`[^`\n]+`", "", body)
    aliases = set(re.findall(r"(?<![!\\])\[((?:sourcefile|artifact|evidence|dbrecord)\d+)\](?![\[(])", plain))
    definitions = set(re.findall(r"(?m)^\s*\[(\d+)\](?:\s+|:\s*)\S", plain))
    without_definitions = re.sub(r"(?m)^\s*\[\d+\](?:\s+|:\s*)\S.*$", "", plain)
    citations = set(re.findall(r"(?<![!\\])\[(\d+)\](?![\[(])", without_definitions))
    findings = []
    if aliases - resolved:
        findings.append("有引用缺少可回读的成果或来源快照。")
    if citations - definitions:
        findings.append("有编号引用未找到对应的参考文献条目。")
    if definitions - citations:
        findings.append("有参考文献条目但正文没有引用标记。")
    scholarly = scholarly_citations(plain)
    percent = re.search(r"\d+(?:\.\d+)?\s*(?:%|％)", plain)
    numeric = percent or re.search(
        r"(?<![A-Za-z0-9_])[pP]\s*(?:<=|>=|<|>|=)\s*0?\.\d+", plain)
    if percent and not aliases & resolved:
        findings.append("百分比未关联可追溯的证据，请核对数据来源。")
    elif numeric and not aliases & resolved:
        findings.append("有数值主张未关联可追溯的证据或成果快照。")
    checks = ["snapshot"]
    if aliases:
        checks.append("evidence_links")
    if citations:
        checks.append("citation")
    if scholarly:
        checks.append("citation_identity")
    if numeric:
        checks.append("computation")
    decision = "REVISE_AND_RETRY" if findings else "ACCEPT_AND_PROCEED" if len(checks) > 1 else "SKIPPED"
    finished = time.time()
    review = dict(id=uuid.uuid4().hex, taskId=task["id"], toolCallId=task["toolCallId"],
                  artifactLogicalName=filename, artifactVersionId=task["artifactVersionId"],
                  artifactContentHash=task["artifactContentHash"], reviewLevel="quick",
                  checks=checks, findings=findings, decision=decision, status="completed",
                  notChecked=["claim_support", "computation"], finishedAt=finished)
    return dict(task=dict(task, status="completed", reviewIds=[review["id"]], finishedAt=finished),
                review=review)


def location(ops, ref, task):
    base = recovery.location(ops, ref)
    if base and re.fullmatch("[a-f0-9]{32}", task["id"]):
        return base.parent.parent / "quick-v1" / (lab.digest(base.stem + task["id"]) + ".json")


def result(path, task):
    if not path:
        return
    data = recovery.read(path)
    if not data:
        return
    saved = data["task"]
    if any(saved[k] != task[k] for k in ("id", "toolCallId", "artifactVersionId", "artifactContentHash", "sourceRunId")):
        raise ValueError("wrong audit")
    if saved["status"] == "completed":
        review = data["review"]
        if (saved["reviewIds"] != [review["id"]] or review["taskId"] != task["id"]
                or any(review[k] != task[k] for k in ("toolCallId", "artifactVersionId", "artifactContentHash", "reviewLevel"))):
            raise ValueError("disconnected review")
    return data


def _run(path, task, filename, body, resolved):
    try:
        try:
            data = check(task, filename, body, resolved)
        except Exception:
            data = dict(task=dict(task, status="failed", finishedAt=time.time()))
        recovery.write(path, data)
    except (OSError, ValueError):
        logging.getLogger(__name__).warning("Quick review could not be saved")
    finally:
        with _lock:
            _pending.discard(path)


def schedule(ops, ref, state, v):
    """Return the durable result, or enqueue once. On restart use the original deadline."""
    task = v["quick_task"]
    try:
        path = location(ops, ref, task)
        if not path:
            return dict(error="当前会话不能保存审查记录。")
        with _lock:
            if path in _pending:
                return
            saved = result(path, task)
            if saved:
                return saved
            if len(_pending) >= 32:
                return dict(error="审查队列繁忙，请稍后刷新。")
            resolved = {r["label"] for r in report_refs.cited(state, v)}
            timer = threading.Timer(max(0, task["dueAt"] - time.time()), _run,
                                    (path, dict(task), v["file"], v["text"], resolved))
            timer.daemon = True
            _pending.add(path)
            try:
                timer.start()
            except RuntimeError:
                _pending.discard(path)
                raise
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return dict(error="快速审查记录不可用，请检查本地存储。")
