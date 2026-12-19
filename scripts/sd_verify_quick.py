"""Validate captured WorkSwarm automatic Quick review including the approval split."""
import hashlib
import json
from pathlib import Path
import re
import sys

from sd_verify_host_usage import one, require


def verify(root):
    folder = root / "quick"

    def read(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    def sha(raw):
        return hashlib.sha256(raw).hexdigest()

    spec = (root / "upstream/reviewer.real.spec.ts").read_bytes()
    lines = re.search(r'const QUICK_PROMPT = \[\n(.*?)\n\]\.join\(" "\);', spec.decode(), re.S)[1]
    prompt = " ".join(json.loads(line.strip().rstrip(",")) for line in lines.splitlines())
    sub, ui, host, trace = (read(n) for n in ("submitted", "ui", "host", "trace"))
    session = read("setup")["sessions"][0]
    user = one([m for m in trace if m.get("role") == "user"], "request")
    require(session == sub["session"] == ui["session"] == host["session_id"]
            and host["status"] == "done" and not host["has_more"]
            and sha(spec) == sub["specHash"] and user["content"] == sub["prompt"] == prompt,
            "wrong prompt, session or source")
    execution = one(host["executions"], "chat run")
    final = one([m for m in trace if m.get("event_type") == "chat.final"], "final")
    terminal = one([m for m in trace if m.get("event_type") == "chat.request_completed"
                    and m["request_id"] == final["request_id"]], "final status")
    # WorkSwarm stores chat.final in milliseconds after approval, but in
    # seconds on a direct completion. Check the same interval in both cases.
    final_time = final["timestamp"]
    if final_time >= 10**12:
        final_time /= 1000
    elapsed = terminal["timestamp"] - sub["at"]
    require(execution["state"] == "succeeded" and execution["request_id"] == user["request_id"]
            and terminal["status"] == "success" and 0 < elapsed <= 420
            and sub["at"] <= final_time <= terminal["timestamp"]
            and "ready" in ui["answer"].lower() and "ready" in final["content"].lower(), "main run")
    path = "results/reviewer-report.md"
    body = (folder / "workspace" / path).read_bytes()
    v = read("declared")
    calls = [m["call"] for m in trace if m.get("event_type") == "chat.tool_call"]
    write = one([c for c in calls if c["name"] == "write_file"], "report write")
    publish = one([c for c in calls if c["name"] == "declare_artifact"], "report registration")
    message = one([m for m in trace if m.get("tool_name") == "declare_artifact"], "registration receipt")
    receipt = json.loads(message["result"])
    # Only an approval split introduces a separate reply request. The desktop
    # associates a direct answer with the original request (declared_versions).
    reply = v["request_id"] if v["reply_request"] is None else v["reply_request"]
    require(json.loads(write["arguments"])["content"] == body.decode() == v["text"]
            and v["origin"] == "llm_declared" and json.loads(publish["arguments"])["path"] == path
            and v["file"] == receipt["path"] == path and receipt["sha256"] == sha(body) == v["sha"]
            and reply == final["request_id"] and v["request_id"] == user["request_id"]
            and calls.index(write) < calls.index(publish), "wrong artifact")
    pending = v["quick_task"]
    observation = read("audit")
    task, review = (observation["result"][k] for k in ("task", "review"))
    require(pending["status"] == "queued" and not pending["reviewIds"]
            and pending["id"] == task["id"] == review["taskId"]
            and task["sourceRunId"] == pending["sourceRunId"] == user["request_id"]
            and task["origin"] == pending["origin"] == "artifact_registered"
            and task["reviewLevel"] == pending["reviewLevel"] == review["reviewLevel"] == "quick"
            and task["status"] == review["status"] == "completed" and task["reviewIds"] == [review["id"]]
            and review["toolCallId"] == task["toolCallId"] == pending["toolCallId"]
            == publish["tool_call_id"] == message["tool_call_id"]
            and review["artifactLogicalName"] == path and task["artifactVersionId"] == receipt["version_id"]
            == review["artifactVersionId"] == pending["artifactVersionId"] == "version-" + str(v["id"])
            and review["artifactContentHash"] == task["artifactContentHash"] == pending["artifactContentHash"]
            == sha(body) and review["decision"] == "SKIPPED" and "claim_support" in review["notChecked"],
            "disconnected audit or unsupported verdict")
    queued = read("queued")
    card = read("card")
    require(pending["createdAt"] == task["createdAt"] and task["dueAt"] == task["createdAt"] + 60
            and sub["at"] <= task["createdAt"] <= terminal["timestamp"] <= queued["timestamp"]
            < task["dueAt"] <= task["finishedAt"] == review["finishedAt"]
            <= observation["observed"] < card["clicked"] <= terminal["timestamp"] + 180
            and queued["label"] == queued["open"] == 1 and queued["session"] == session, "review timing")
    if (folder / "detail.json").exists():
        # The full-page text tail can be consumed by the adjacent report.
        # In this layout, use two scoped captures around a separate reload.
        snapshots = (read("detail"), read("detail-reload"))
        nav = read("reload-navigation")
        require(nav["type"] == "reload" and nav["session"] == session
                and snapshots[0]["at"] < nav["at"] < snapshots[1]["at"], "missing reload")
        require(card["session"] == session and card["quick"] == card["name"] == 1
                and card["clicked"] <= card["at"] <= snapshots[0]["at"] < snapshots[1]["at"]
                and snapshots[0]["at"] <= terminal["timestamp"] + 180
                and all((folder / filename).is_file() for filename in
                        ("card.png", "detail.png", "detail-reload.png")), "missing scoped observations")
    else:
        snapshots = (card, read("restored"))
    for snapshot in snapshots:
        require(snapshot["quick"] == snapshot["name"] == 1 and snapshot["session"] == session
                and "快速\nreviewer-report.md" in snapshot["body"] and "未核验论点" in snapshot["body"]
                and "已跳过引用检查" in snapshot["body"], "card not verified")
    events = [json.loads(line) for line in (folder/"meter.jsonl").read_bytes().splitlines()]
    streams = [e for e in events if e["event"] == "start" and e["stream"]]
    require(all(e["model"] == "deepseek-flash" for e in streams)
            and {"write_file", "declare_artifact"} <= set(streams[0]["tools"]), "tool discovery")
    ends = [one([e for e in events if e["event"] == "end" and e["num"] == s["num"]], "model end")
            for s in streams]
    stats = host["session_usage"]["main"]
    require(len(ends) == stats["calls_total"] > 0
            and sum(e["usage"]["prompt_tokens"] for e in ends) == stats["input_tokens"]
            and sum(e["usage"]["completion_tokens"] for e in ends) == stats["output_tokens"], "usage")
    return dict(mainSeconds=round(elapsed, 3), reviewAfterRegistration=round(task["finishedAt"]-task["createdAt"], 3),
                tools=[c["name"] for c in calls], usage=stats, review=review["status"],
                verdict=review["decision"], strictPass=False)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), indent=2))
