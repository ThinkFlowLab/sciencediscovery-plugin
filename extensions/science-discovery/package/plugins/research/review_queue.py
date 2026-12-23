"""Durable Reviewer task queue aligned with SD ReviewerAuditCoordinator.

Tasks are stored in session state (`review_tasks`) so automatic quiet windows,
coalescing, manual priority, cancellation and restart recovery survive process
restarts. The queue never runs checks itself; it decides what should run and
persists every transition.
"""

import json
import time
import uuid
from pathlib import Path

from . import lab

QUICK_QUIET = 60.0
DEEP_QUIET = 120.0
DEEP_COOLDOWN = 300.0
MAX_TASKS = 100
TERMINAL = {"completed", "failed", "cancelled", "skipped", "superseded"}
NON_REPORT_STAGES = {"literature", "analysis", "evolve", "design", "review"}


def _artifact_key(version):
    root = version.get("artifact_root")
    if type(root) is int:
        return ("root", root)
    receipt = ""
    try:
        receipt = lab.receipt_title(version) or ""
    except Exception:
        receipt = ""
    judgment = version.get("judgment")
    return [
        "artifact", version.get("branch"), version.get("stage"), version.get("file"),
        judgment.get("scorecard") if isinstance(judgment, dict) else None,
        receipt,
    ]


def _target_key(target):
    key = target.get("artifactKey")
    if isinstance(key, list):
        return tuple(key)
    if isinstance(key, tuple):
        return key
    return ()


def _version_by_id(state, version_id):
    for version in state.get("versions", []):
        if isinstance(version, dict) and version.get("id") == version_id:
            return version
    return None


def _valid_version(version):
    return (
        isinstance(version, dict)
        and type(version.get("id")) is int
        and isinstance(version.get("sha"), str)
        and bool(version["sha"])
    )


def report_candidate(version):
    if not isinstance(version, dict):
        return False
    if version.get("cut") or version.get("stage") in NON_REPORT_STAGES:
        return False
    name = version.get("file")
    suffix = Path(name).suffix.lower() if isinstance(name, str) and name else ""
    if version.get("stage") == "report":
        return not name or suffix in (".md", ".markdown")
    if version.get("origin") == "llm_declared":
        return suffix in (".md", ".markdown")
    return False


def tasks(state):
    value = state.setdefault("review_tasks", [])
    if not isinstance(value, list):
        value = state["review_tasks"] = []
    return value


def task_by_id(state, task_id):
    for task in tasks(state):
        if isinstance(task, dict) and task.get("id") == task_id:
            return task
    return None


def automatic_not_before(state, level, now=None):
    now = time.time() if now is None else float(now)
    quiet = DEEP_QUIET if level == "deep" else QUICK_QUIET
    earliest = now + quiet
    if level == "deep":
        completed = [
            task for task in tasks(state)
            if (isinstance(task, dict)
                and task.get("origin") == "artifact_registered"
                and task.get("reviewLevel") == "deep"
                and task.get("status") == "completed"
                and isinstance(task.get("finishedAt"), (int, float)))
        ]
        if completed:
            latest = max(task["finishedAt"] for task in completed)
            earliest = max(earliest, latest + DEEP_COOLDOWN)
    return earliest


def _trim(state):
    items = tasks(state)
    while len(items) > MAX_TASKS:
        removable = next((i for i, task in enumerate(items)
                          if isinstance(task, dict) and task.get("status") in TERMINAL), None)
        if removable is None:
            break
        items.pop(removable)


def _new_task(origin, level, source_run, now, due_at, targets):
    return dict(
        id=uuid.uuid4().hex,
        origin=origin,
        reviewLevel=level,
        sourceRunId=source_run,
        status="queued",
        createdAt=now,
        updatedAt=now,
        dueAt=due_at,
        versions=targets,
        checkpointMessageId=uuid.uuid4().hex,
        feedbackPolicy="record",
        reviewIds=[],
    )


def _target(version):
    return dict(
        versionId=version["id"],
        sha=version["sha"],
        artifactKey=_artifact_key(version),
    )


def admit_automatic(state, version, *, source_run, level, now=None):
    if level not in ("quick", "deep"):
        raise ValueError("unsupported review level")
    if not _valid_version(version):
        raise ValueError("invalid version")
    now = time.time() if now is None else float(now)
    for task in tasks(state):
        if not isinstance(task, dict) or task.get("status") not in ("queued", "running"):
            continue
        if any(target.get("versionId") == version["id"]
               and target.get("sha") == version["sha"]
               for target in task.get("versions", [])):
            return task
    key = _artifact_key(version)
    if source_run:
        for task in tasks(state):
            if (not isinstance(task, dict) or task.get("origin") != "artifact_registered"
                    or task.get("status") != "queued"
                    or task.get("reviewLevel") != level
                    or task.get("sourceRunId") != source_run):
                continue
            versions = [v for v in task.get("versions", [])
                        if _target_key(v) != tuple(key)]
            versions.append(_target(version))
            task["versions"] = versions
            task["updatedAt"] = now
            task["dueAt"] = automatic_not_before(state, level, now)
            return task
    task = _new_task(
        "artifact_registered", level, source_run, now,
        automatic_not_before(state, level, now), [_target(version)],
    )
    tasks(state).append(task)
    _trim(state)
    return task


def latest_report_candidates(state):
    latest = {}
    for version in state.get("versions", []):
        if _valid_version(version) and report_candidate(version):
            key = tuple(_artifact_key(version))
            current = latest.get(key)
            if current is None or version["id"] > current["id"]:
                latest[key] = version
    return sorted(latest.values(), key=lambda item: item["id"], reverse=True)


def admit_manual(state, *, level, now=None, version=None):
    if level not in ("quick", "deep"):
        raise ValueError("unsupported review level")
    now = time.time() if now is None else float(now)
    if version is not None:
        candidates = [version] if _valid_version(version) else []
    else:
        candidates = latest_report_candidates(state)
    if not candidates:
        return None
    task = _new_task("manual", level, None, now, now, [_target(v) for v in candidates])
    tasks(state).append(task)
    _trim(state)
    return task


def start_task(state, task_id, now=None):
    now = time.time() if now is None else float(now)
    task = task_by_id(state, task_id)
    if not task or task.get("status") != "queued":
        return None
    task.update(status="running", startedAt=now, updatedAt=now)
    return task


def _finding_for(finding):
    if not isinstance(finding, dict):
        return None
    severity = str(finding.get("severity") or "warning").lower()
    message = str(finding.get("message") or finding.get("issue") or "").strip()
    if not message:
        return None
    return {
        "code": str(finding.get("code") or "REVIEW_FINDING"),
        "evidenceRefs": [str(x) for x in (finding.get("evidenceRefs") or [])][:8],
        "message": message[:500],
        "severity": "critical" if severity in ("high", "critical") else "warning",
    }


def feedback_for(task, reviews, session_id="", now=None):
    """Build SD ReviewFeedback from completed ArtifactReviewRun results."""
    now = time.time() if now is None else float(now)
    reviews = [r for r in (reviews or []) if isinstance(r, dict)]
    findings = []
    for review in reviews:
        for item in review.get("findings") or []:
            normalized = _finding_for(item)
            if normalized:
                findings.append(normalized)
    critical = sum(1 for f in findings if f["severity"] == "critical")
    warning = sum(1 for f in findings if f["severity"] == "warning")
    inconclusive = sum(1 for r in reviews if r.get("smartStatus") == "inconclusive")
    version_ids = []
    for target in task.get("versions") or []:
        if isinstance(target, dict) and target.get("versionId") is not None:
            ident = "version-" + str(target["versionId"])
            if ident not in version_ids:
                version_ids.append(ident)
    review_ids = [str(r["id"]) for r in reviews if r.get("id")]
    payload = json.dumps({
        "artifactVersionIds": version_ids,
        "policy": "record",
        "reviewIds": review_ids,
    }, sort_keys=True, ensure_ascii=False)
    return {
        "artifactVersionIds": version_ids,
        "createdAt": reviewer_iso(now),
        "feedbackFingerprint": lab.digest(payload),
        "id": str(uuid.uuid4()),
        "findings": findings[:12],
        "policy": "record",
        "reviewIds": review_ids,
        "sessionId": session_id,
        "status": "ready",
        "summary": {"critical": critical, "inconclusive": inconclusive,
                    "warning": warning},
        "taskId": task.get("id"),
    }


def reviewer_iso(ts):
    from .reviewer import iso_time
    return iso_time(ts)


def attach_feedback(state, task, reviews, session_id="", now=None):
    """Persist durable feedback + checkpoint text on the session state."""
    from . import reviewer

    now = time.time() if now is None else float(now)
    if not isinstance(task, dict):
        return None
    reviews = [r for r in (reviews or []) if isinstance(r, dict)]
    task["checkpointMessageId"] = task.get("checkpointMessageId") or uuid.uuid4().hex
    task["checkpointStatus"] = "completed"
    task["checkpointPublishedAt"] = task.get("checkpointPublishedAt") or reviewer_iso(now)
    task["checkpointUpdatedAt"] = reviewer_iso(now)
    task["checkpointContent"] = reviewer.checkpoint_content(reviews)
    feedback = feedback_for(task, reviews, session_id=session_id, now=now)
    items = state.setdefault("review_feedback", [])
    if not isinstance(items, list):
        items = state["review_feedback"] = []
    if not any(isinstance(x, dict) and x.get("feedbackFingerprint") == feedback["feedbackFingerprint"]
               and x.get("taskId") == feedback["taskId"] for x in items):
        items.append(feedback)
        del items[:-50]
    task["feedbackId"] = feedback["id"]
    return feedback


def finish_task(state, task_id, status, *, resultId=None, error=None, reviews=None,
                session_id="", now=None):
    now = time.time() if now is None else float(now)
    task = task_by_id(state, task_id)
    if not task:
        return None
    task.update(status=status, finishedAt=now, updatedAt=now)
    if resultId:
        task["resultId"] = resultId
        ids = list(task.get("reviewIds") or [])
        if resultId not in ids:
            ids.append(resultId)
        task["reviewIds"] = ids
    if error:
        task["error"] = error
    if status == "completed" and reviews is not None:
        attach_feedback(state, task, reviews, session_id=session_id, now=now)
    elif status in ("failed", "cancelled"):
        from . import reviewer
        task["checkpointStatus"] = "failed" if status == "failed" else "cancelled"
        task["checkpointUpdatedAt"] = reviewer.iso_time(now)
        task["checkpointContent"] = reviewer.checkpoint_content([], error or status)
    return task


def pick_next(state, now=None):
    now = time.time() if now is None else float(now)
    ready = [
        task for task in tasks(state)
        if (isinstance(task, dict) and task.get("status") == "queued"
            and isinstance(task.get("dueAt"), (int, float))
            and task["dueAt"] <= now)
    ]
    if not ready:
        return None
    ready.sort(key=lambda task: (
        0 if task.get("origin") == "manual" else 1,
        task.get("createdAt", 0),
    ))
    return ready[0]


def cancel(state, task_id=None, now=None):
    now = time.time() if now is None else float(now)
    count = 0
    for task in tasks(state):
        if not isinstance(task, dict) or task.get("status") not in ("queued", "running"):
            continue
        if task_id is not None and task.get("id") != task_id:
            continue
        task.update(status="cancelled", finishedAt=now, updatedAt=now,
                    error="用户已停止审查。")
        count += 1
    return count


def recover_interrupted(state, now=None):
    now = time.time() if now is None else float(now)
    count = 0
    for task in tasks(state):
        if isinstance(task, dict) and task.get("status") == "running":
            task.update(status="queued", updatedAt=now,
                        error="服务已重启，审查任务已重新排队。")
            count += 1
    return count


def refresh_targets(state, task):
    """Replace targets with each artifact's latest readable version."""
    changed = False
    refreshed = []
    for target in task.get("versions", []):
        key = _target_key(target)
        candidates = [
            version for version in state.get("versions", [])
            if (isinstance(version, dict) and type(version.get("id")) is int
                and not version.get("cut") and tuple(_artifact_key(version)) == key)
        ]
        if not candidates:
            changed = True
            continue
        latest = max(candidates, key=lambda item: item["id"])
        if (latest.get("id") != target.get("versionId")
                or latest.get("sha") != target.get("sha")):
            changed = True
        replacement = _target(latest)
        if replacement not in refreshed:
            refreshed.append(replacement)
    if refreshed != task.get("versions"):
        task["versions"] = refreshed
        changed = True
    if not refreshed:
        task["status"] = "superseded"
        task["finishedAt"] = time.time()
        task.setdefault("error", "没有可审查的最新报告版本。")
    return changed


def current_version(state, target):
    key = _target_key(target)
    candidates = [
        version for version in state.get("versions", [])
        if (isinstance(version, dict) and type(version.get("id")) is int
            and not version.get("cut") and tuple(_artifact_key(version)) == key)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: item["id"])


def record_manual_review(state, version, level, job_id, *, status="completed",
                         error=None, now=None, reviews=None, session_id=""):
    """Persist one manual reviewer result in the durable task queue."""
    now = time.time() if now is None else float(now)
    task = _new_task("manual", level, None, now, now, [_target(version)])
    task.update(status=status, startedAt=now, finishedAt=now, resultId=job_id,
                reviewIds=[job_id] if job_id else [])
    if error:
        task["error"] = error
    if status == "completed" and reviews is not None:
        attach_feedback(state, task, reviews, session_id=session_id, now=now)
    elif status in ("failed", "cancelled"):
        from . import reviewer
        task["checkpointStatus"] = "failed" if status == "failed" else "cancelled"
        task["checkpointContent"] = reviewer.checkpoint_content([], error or status)
        task["checkpointUpdatedAt"] = reviewer.iso_time(now)
    tasks(state).append(task)
    _trim(state)
    return task
