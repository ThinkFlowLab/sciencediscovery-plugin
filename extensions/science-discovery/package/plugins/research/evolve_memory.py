"""Per-task cross-run memory for Evolve (plugin-local, separate from science memory).

Enabled per task through ``design["memory"] = {"enabled": bool, "taskId": str}``.
A task id is isolated by a hash-named JSON file under the plugin state
directory ``evolve-memory/``.  The injected/returned summary is always bounded
by ``MAX_SUMMARY_CHARS``; every storage error is swallowed so memory can never
stop or alter a search.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import tempfile
import time
from pathlib import Path

from . import setup_sd

MAX_SUMMARY_CHARS = 2000
MAX_ENTRY_CHARS = 500
MAX_ENTRIES = 8
MAX_TASK_ID = 120
STORE_NAME = "evolve-memory"
SCHEMA_VERSION = 1
PROMPT_PREFIX = "跨运行任务记忆（仅同一任务的历史摘要，可能过时；以本轮实测为准，不得复制历史代码或跳过验证）：\n"
MAX_PROMPT_CHARS = MAX_SUMMARY_CHARS + len(PROMPT_PREFIX)

_log = logging.getLogger(__name__)


class MemoryError_(ValueError):
    """Invalid memory configuration (never raised from storage operations)."""


def store_dir() -> Path:
    return setup_sd.STATE_DIR / STORE_NAME


def normalize_task_id(task_id) -> str:
    if not isinstance(task_id, str):
        raise MemoryError_("任务记忆标识须为字符串")
    value = " ".join(task_id.split())
    if not value or len(value) > MAX_TASK_ID or any(ord(c) < 32 for c in value):
        raise MemoryError_(f"任务记忆标识须为 1–{MAX_TASK_ID} 个字符的单行文本")
    return value


def task_id_for(d) -> str:
    """Explicit task id, else the objective hash so unrelated tasks never share."""
    cfg = d.get("memory") if isinstance(d, dict) else None
    if isinstance(cfg, dict):
        explicit = cfg.get("taskId")
        if isinstance(explicit, str) and explicit.strip():
            return normalize_task_id(explicit)
    objective = str((d or {}).get("objective") or "").strip()
    return "objective:" + hashlib.sha256(objective.encode("utf-8")).hexdigest()[:16]


def task_key(task_id: str) -> str:
    return hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:32]


def path_for(task_id: str) -> Path:
    return store_dir() / (task_key(task_id) + ".json")


def enabled(d) -> bool:
    cfg = d.get("memory") if isinstance(d, dict) else None
    return bool(isinstance(cfg, dict) and cfg.get("enabled"))


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    if limit <= 1:
        return "…"[:limit]
    return text[: limit - 1] + "…"


def _read_entries(task_id: str) -> list[dict]:
    path = path_for(task_id)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data.get("entries") if isinstance(data, dict) else None
    return [e for e in entries if isinstance(e, dict)][-MAX_ENTRIES:]


def entries_count(d) -> int:
    try:
        return len(_read_entries(task_id_for(d)))
    except Exception:
        return 0


def _format_entry(entry: dict) -> str:
    parts = [str(entry.get("at", ""))[:16].replace("T", " ")]
    for key in ("algorithm", "kind", "status"):
        value = entry.get(key)
        if value:
            parts.append(str(value))
    if entry.get("evaluated") is not None:
        parts.append("评测 " + str(entry.get("evaluated")))
    if entry.get("best") is not None:
        parts.append("优选 #" + str(entry.get("winner", "?")) + " " + str(entry.get("best")))
    line = " · ".join(parts)
    change = entry.get("change")
    if change:
        line += " · " + str(change)
    return line


def load_entries(d) -> list[dict]:
    if not enabled(d):
        return []
    return _read_entries(task_id_for(d))


def load_summary(d, limit: int = MAX_SUMMARY_CHARS) -> str:
    """Bounded newest-first summary; empty when disabled or on any error."""
    if not enabled(d):
        return ""
    limit = max(1, min(int(limit), MAX_SUMMARY_CHARS))
    try:
        entries = _read_entries(task_id_for(d))
        lines: list[str] = []
        used = 0
        for entry in reversed(entries):
            line = "- " + _clip(_format_entry(entry), MAX_ENTRY_CHARS - 2)
            extra = len(line) + (1 if lines else 0)
            if used + extra <= limit:
                lines.append(line)
                used += extra
                continue
            room = limit - used - (1 if lines else 0)
            if room >= 2:
                lines.append(line[: room - 1] + "…")
            break
        text = "\n".join(lines)
        return text if len(text) <= limit else text[: limit - 1] + "…"
    except Exception as exc:  # memory must never affect search
        _log.debug("evolve memory read skipped: %s", type(exc).__name__)
        return ""


def prompt_block(summary: str) -> str:
    if not summary:
        return ""
    return PROMPT_PREFIX + summary[:MAX_SUMMARY_CHARS]


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return value


def _from_job(d, job: dict, status: str) -> dict:
    nodes = job.get("nodes")
    if not isinstance(nodes, list):
        nodes = job.get("items") if isinstance(job.get("items"), list) else []
    winner = job.get("winner")
    if not isinstance(winner, int):
        winner = job.get("selected") if isinstance(job.get("selected"), int) else None
    best = None
    change = ""
    scored = []
    for position, node in enumerate(nodes):
        if not isinstance(node, dict):
            continue
        index = node.get("index", position)
        if isinstance(index, int) and index > 0:
            value = _number(node.get("score"))
            if value is None:
                value = _number(node.get("size"))
            if value is not None:
                scored.append(index)
        if isinstance(index, int) and winner is not None and index == winner:
            value = _number(node.get("score"))
            if value is None:
                value = _number(node.get("size"))
            if value is not None:
                best = value
            summary = node.get("changeSummary") or node.get("change") or ""
            if isinstance(summary, str):
                change = summary
    evaluated = job.get("evaluated")
    if not isinstance(evaluated, int):
        evaluated = len(scored)
    return dict(
        at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        algorithm=str(job.get("algorithm") or d.get("algorithm") or ""),
        kind=str(d.get("kind") or ""),
        status=status,
        evaluated=evaluated,
        winner=winner if isinstance(winner, int) else 0,
        best=best,
        change=_clip(change, MAX_ENTRY_CHARS),
    )


def _from_progress(d, status: str) -> dict:
    progress = d.get("progress") if isinstance(d.get("progress"), list) else []
    scored = []
    best = None
    winner = None
    for node in progress:
        if not isinstance(node, dict):
            continue
        index = node.get("index")
        value = _number(node.get("score"))
        if isinstance(index, int) and index > 0 and value is not None:
            scored.append(index)
            if best is None or value > best:
                best = value
                winner = index
    return dict(
        at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        algorithm=str(d.get("algorithm") or ""),
        kind=str(d.get("kind") or ""),
        status=status,
        evaluated=len(scored),
        winner=winner or 0,
        best=best,
        change="",
    )


def _write_entries(task_id: str, entries: list[dict]) -> bool:
    try:
        root = store_dir()
        if root.is_symlink():
            return False
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = path_for(task_id)
        if path.is_symlink():
            return False
        payload = dict(
            schemaVersion=SCHEMA_VERSION,
            taskHash=task_key(task_id),
            updatedAt=time.strftime("%Y-%m-%dT%H:%M:%S"),
            entries=entries[-MAX_ENTRIES:],
        )
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        fd, tmp = tempfile.mkstemp(prefix=".evolve-memory-", dir=str(root))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        return True
    except Exception as exc:
        _log.debug("evolve memory write skipped: %s", type(exc).__name__)
        return False


def remember(d, entry: dict) -> bool:
    if not enabled(d):
        return False
    try:
        task_id = task_id_for(d)
        entries = _read_entries(task_id)
        entries.append(dict(entry))
        return _write_entries(task_id, entries[-MAX_ENTRIES:])
    except Exception as exc:
        _log.debug("evolve memory append skipped: %s", type(exc).__name__)
        return False


def on_run_finished(d, *, job: dict | None = None, status: str | None = None) -> bool:
    """Record a compact summary for the run. Never raises."""
    try:
        if not enabled(d):
            return False
        state = status or ("done" if job else str(d.get("status") or "done"))
        entry = _from_job(d, job, state) if isinstance(job, dict) else _from_progress(d, state)
        return remember(d, entry)
    except Exception as exc:
        _log.debug("evolve memory summary skipped: %s", type(exc).__name__)
        return False


def clear(target) -> dict:
    """Remove one task's memory file. Accepts a design dict or a task id."""
    try:
        task_id = target if isinstance(target, str) else task_id_for(target)
        task_id = normalize_task_id(task_id)
        path = path_for(task_id)
        root = store_dir().resolve()
        if path.parent.resolve() != root:
            return dict(cleared=False, taskId=task_id)
        existed = path.is_file() and not path.is_symlink()
        if existed:
            path.unlink()
        return dict(cleared=existed, taskId=task_id)
    except Exception as exc:
        _log.debug("evolve memory clear skipped: %s", type(exc).__name__)
        return dict(cleared=False, taskId="")


def status(d) -> dict:
    task_id = ""
    try:
        task_id = task_id_for(d)
    except Exception:
        pass
    return dict(
        enabled=enabled(d),
        taskId=task_id,
        entries=entries_count(d) if task_id else 0,
        chars=len(load_summary(d)),
        maxChars=MAX_SUMMARY_CHARS,
        maxEntryChars=MAX_ENTRY_CHARS,
        maxEntries=MAX_ENTRIES,
        store=STORE_NAME,
    )
