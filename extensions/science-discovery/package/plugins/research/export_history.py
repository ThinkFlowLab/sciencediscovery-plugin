"""Durable record of finished study-package exports (aligned with SD desktop).

SD keeps one row per export task in `export-history.json`, newest first, at
most 200 rows. The plugin cannot know the browser's download directory, so a
row has no filesystem path; it records what the plugin does know (package
identity, bytes, time, session, level) and lets the reader search, filter and
remove the record without touching the downloaded file.
"""

import json
import logging
from datetime import datetime, timezone

LIMIT = 200


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and value >= 0


def valid(row):
    return (
        isinstance(row, dict)
        and isinstance(row.get("id"), str) and bool(row["id"].strip())
        and isinstance(row.get("token"), str) and bool(row["token"].strip())
        and isinstance(row.get("filename"), str)
        and _number(row.get("bytes"))
        and isinstance(row.get("savedAt"), str)
    )


def sanitize(rows, limit=LIMIT):
    if not isinstance(rows, list):
        return []
    cleaned = []
    for row in rows:
        if not valid(row):
            continue
        item = {
            "id": row["id"],
            "token": row["token"],
            "filename": row["filename"],
            "bytes": int(row["bytes"]),
            "savedAt": row["savedAt"],
            "path": row.get("path") if isinstance(row.get("path"), str) else "",
        }
        for key in ("projectId", "sessionId", "sessionTitle"):
            if isinstance(row.get(key), str) and row[key]:
                item[key] = row[key]
        if row.get("level") in ("necessary", "complete"):
            item["level"] = row["level"]
        cleaned.append(item)
    cleaned.sort(key=lambda item: item["savedAt"], reverse=True)
    return cleaned[:limit]


def record(rows, entry, limit=LIMIT):
    """Add a finished export, or replace the row of the same task."""
    if not valid(entry):
        raise ValueError("invalid export history entry")
    current = [row for row in sanitize(rows, limit) if row["id"] != entry["id"]]
    return sanitize([entry, *current], limit)


def forget(rows, identifier):
    """Drop one record; the downloaded file is never touched."""
    current = sanitize(rows)
    kept = [row for row in current if row["id"] != identifier]
    return kept, len(kept) != len(current)


def visible(rows, query="", project="all"):
    needle = (query or "").strip().casefold()
    result = []
    for row in sanitize(rows):
        if project not in ("", "all") and row.get("projectId") != project:
            continue
        if needle:
            haystack = (row.get("filename", "") + "\n" + row.get("sessionTitle", "")).casefold()
            if needle not in haystack:
                continue
        result.append(row)
    return result


def projects(rows):
    seen = []
    for row in sanitize(rows):
        project = row.get("projectId")
        if project and project not in seen:
            seen.append(project)
    return seen


def format_bytes(count):
    if not _number(count):
        return "未知"
    if count < 1024:
        return f"{int(count)} B"
    if count < 1024**2:
        return f"{count / 1024:.1f} KiB"
    if count < 1024**3:
        return f"{count / 1024**2:.1f} MiB"
    return f"{count / 1024**3:.1f} GiB"


def saved_at(value):
    """Render the stored ISO timestamp in local time; keep unknown text as-is."""
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.astimezone().strftime("%Y-%m-%d %H:%M")
    except (ValueError, AttributeError, TypeError):
        return str(value)


async def setting(ops):
    from openjiuwen.core.extension.data import StateRef
    from .extension import PKG, lab

    meta = getattr(getattr(ops, "session_context", None), "metadata", None) or {}
    identity = [meta.get("user_id", ""), meta.get("team_name") or ""]
    key = "export_history_" + lab.digest(json.dumps(identity))[:40]
    return StateRef(PKG, key, scope="application")


async def load(ops):
    from . import recovery

    ref = await setting(ops)
    try:
        snap = await recovery.get(ops, ref)
        if snap.exists and isinstance(snap.value, dict):
            return sanitize(snap.value.get("records"))
    except Exception:
        logging.getLogger(__name__).warning("Export history unreadable")
    return []


async def remember(ops, entry):
    """Record one export; failure never blocks the export page itself."""
    from . import recovery

    try:
        rows = record(await load(ops), entry)
        ref = await setting(ops)
        snap = await recovery.get(ops, ref)
        result = await recovery.put(
            ops, ref, {"records": rows}, expected_version=snap.version
        )
        if getattr(result, "is_set", True) is False:
            # A concurrent export changed the history; retry once on fresh state.
            snap = await recovery.get(ops, ref)
            await recovery.put(
                ops, ref, {"records": rows}, expected_version=snap.version
            )
        return rows
    except Exception:
        logging.getLogger(__name__).warning("Export history could not be saved")
        return []


async def remove(ops, identifier):
    from . import recovery

    ref = await setting(ops)
    snap = await recovery.get(ops, ref)
    rows = sanitize(snap.value.get("records")) if snap.exists and isinstance(snap.value, dict) else []
    kept, found = forget(rows, identifier)
    if found:
        result = await recovery.put(
            ops, ref, {"records": kept}, expected_version=snap.version
        )
        if getattr(result, "is_set", True) is False:
            raise RuntimeError("导出记录已变化，请刷新后重试。")
    return found


def entry_from_export(token, raw_size, state, material, ops=None):
    """Build a history row from the export page inputs."""
    context = getattr(ops, "session_context", None)
    meta = getattr(context, "metadata", None) or {}
    title = ""
    try:
        from . import evidence

        title = evidence.export_title(state, material)
    except Exception:
        branches = state.get("branches") or []
        title = branches[0].get("name", "") if branches else ""
    return {
        "id": token,
        "token": token,
        "filename": "ScienceDiscovery.sdresearch",
        "bytes": raw_size,
        "savedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "path": "",
        "level": "complete" if material else "necessary",
        **({"projectId": meta["project_id"]} if isinstance(meta.get("project_id"), str) and meta["project_id"] else {}),
        **({"sessionId": context.session_id} if context is not None and getattr(context, "session_id", None) else {}),
        **({"sessionTitle": title} if title else {}),
    }
