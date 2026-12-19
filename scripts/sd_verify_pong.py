"""Verify the public WorkSwarm replay of the desktop conversation PONG case."""
import json
from pathlib import Path
import re
import sys

from sd_verify_host_usage import check as usage, one, require


def check(folder):
    def read(name):
        return json.loads((folder / (name + ".json")).read_text(encoding="utf-8"))

    setup, before, submit, ui = map(read, ("setup", "before", "submitted", "ui"))
    sid = one(setup["sessions"], "session")
    marker = setup["marker"]
    require(re.fullmatch(r"PONG-\d{13}", marker) and marker == submit["marker"], "unexpected marker")
    require(sid == before["session"] == submit["session"] == ui["session"]
            and before["project"] == setup["project_id"] and before["runs"] == [], "fixture")
    require(submit["button"] == "chat-panel-input-send", "wrong action")
    rid, rpc = one([(k, v) for k, v in read("rpc").items() if v["method"] == "chat.send"], "send")
    require(rpc["ok"] is True and before["observedAt"] <= submit["at"] <= rpc["sent"]
            <= rpc["response"], "submission not accepted")
    result = usage(folder)
    require(list(result["runs"]) == [rid], "execution does not match submission")
    trace = read("trace")
    user = one([x for x in trace if x["role"] == "user"], "prompt")
    require(user["content"] == f"Reply with exactly {marker} and nothing else.", "prompt drift")
    terminal = one([x for x in trace if x.get("event_type") == "chat.request_completed"], "terminal")
    final = one([x for x in trace if x.get("event_type") == "chat.final"], "answer")
    require(final["role"] == "assistant" and final["request_id"] == rid
            and final["content"] == marker and final["agent_template_name"] == "sd-sciencediscovery",
            "unexpected assistant reply")
    meter = [json.loads(line) for line in (folder / "meter.jsonl").read_text().splitlines()]
    stream = one([x for x in meter if x["event"] == "start" and x["stream"] and x["tools"]], "stream")
    end = one([x for x in meter if x["event"] == "end" and x["num"] == stream["num"]], "stream end")
    require(end["contentDeltas"] > 0 and "stop" in end["finishReasons"], "missing streamed answer")

    persisted, after = read("persisted"), read("persisted-after-ui")
    for snapshot in (persisted, after):
        require(snapshot["session"] == sid and snapshot["project"] == setup["project_id"]
                and snapshot["request"] == rid and snapshot["status"] == "succeeded", "run mismatch")
        msg = one(snapshot["history"], "persisted answer")
        require(msg["role"] == "assistant" and msg["event_type"] == "chat.final"
                and msg["request_id"] == rid and msg["content"] == marker, "persistence mismatch")
    require(0 <= persisted["observedAt"] - rpc["response"] <= 30, "run not observed in time")
    require(terminal["timestamp"] <= ui["observedAt"] <= after["observedAt"]
            and ui["observedAt"] - terminal["timestamp"] <= 60, "UI deadline or missing re-read")
    require(ui["role"] == "assistant" and ui["selector"] == ".chat-bubble.assistant"
            and marker in ui["answer"] and (folder / "bubble.png").stat().st_size, "bubble mismatch")
    return dict(session=sid, request=rid, marker=marker, **result["runs"][rid],
                buttonToDisplaySeconds=round(ui["observedAt"] - submit["at"], 3),
                streamDeltas=end["contentDeltas"], persisted=True)


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1] if len(sys.argv) > 1 else "pong")), indent=2))
