"""Cross-check isolated WorkSwarm desktop evidence. No upstream CI verdict."""
import hashlib
import json
import sys
from pathlib import Path

from sd_verify_native_cases import command, connectivity, meter, one, read, require, stop, usage


def submission(folder, spec_name):
    spec = (folder.parent / "upstream" / (spec_name + ".real.spec.ts")).read_bytes()
    meta, form = read(folder, "setup"), read(folder, "submitted")
    user = one([e for e in read(folder, "trace") if e["role"] == "user"], "user turn")
    run = one(read(folder, "host")["executions"], "host execution")
    prompt = form["prompt"].replace(meta["marker"], "${marker}")
    require(hashlib.sha256(spec).hexdigest() == form["specHash"] and prompt.encode() in spec
            and form["prompt"] == user["content"], "spec or prompt changed")
    require(form["session"] == meta["sessions"][0] == run["session_id"]
            and user["request_id"] == run["request_id"]
            and form["at"] <= user["timestamp"], "mixed sessions or requests")
    return run


def check(root):
    p = root / "pong"
    run = submission(p, "conversation")
    marker = read(p, "setup")["marker"]
    obs = read(p, "observations")
    ui = read(p, "ui")
    reply = one([m for m in read(p, "trace") if m.get("event_type") == "chat.final"], "final")
    stream = one([r for r in meter(p) if r["event"] == "start" and r["tools"] and r["stream"]], "stream")
    end = one([r for r in meter(p) if r["event"] == "end" and r["num"] == stream["num"]], "end")
    require(marker.startswith("PONG-") and reply["content"] == marker == ui["answer"] == obs["assistant"]
            and obs["request"] == run["request_id"] == reply["request_id"]
            and ui["session"] == run["session_id"] and run["state"] == obs["state"] == "succeeded"
            and end["contentDeltas"] == obs["deltas"] > 0 and "stop" in end["finishReasons"]
            and 0 <= ui["observedAt"] - reply["timestamp"] <= 60, "reply mismatch")
    approval = root / "approval"
    submission(approval, "permission")
    permission = command(approval)
    require(permission["marker"] in read(approval, "ui")["answer"], "tool output missing from UI")

    early, late = root / "smoke_stop", root / "stop_stream"
    for folder in (early, late):
        submission(folder, "conversation")
    action = read(early, "action")
    require(0 <= action["appeared"] - read(early, "submitted")["at"] <= 60
            and action["appeared"] <= read(early, "trace")[-1]["timestamp"] <= action["time"]
            and not any(e.get("event_type") == "chat.llm_call_start" for e in read(early, "trace")),
            "unexpected early stop timing")
    start, first, finish = meter(late)
    t1, t2 = [read(late, k)["clickAt"] for k in ("direct", "native")]
    require(start["num"] == first["num"] == finish["num"] and first["event"] == "first"
            and start["stream"] and finish["event"] == "end"
            and first["timestamp"] < t1 <= t2 <= read(late, "trace")[-1]["timestamp"] < finish["timestamp"],
            "supplemental stop timing mismatch")

    upload = root / "upload"
    row = read(upload, "setup")["marker"]
    filename = f"desktop-real-{row}.csv"
    attachment = read(upload, "observations")
    require(attachment["file"] == filename and (upload / filename).read_bytes() ==
            f"id,value\n1,{row}\n".encode(), "wrong upload fixture")
    return dict(pong=obs, earlyStop=stop(early), supplementalStop=stop(late),
                upstreamEndSecondsAfterFirstNativeClick=round(finish["timestamp"] - t1, 3),
                models=connectivity(root / "modelprobe"), approval=permission, upload=attachment,
                settings=read(root / "runnerlocal", "observations"),
                accounting={folder.name: usage(folder) for folder in (p, approval)})


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1] if len(sys.argv) > 1 else ".")), ensure_ascii=False, indent=2))
