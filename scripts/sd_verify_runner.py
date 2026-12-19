"""Offline checks for the two real Runner journeys and one separate positive control."""
import hashlib
import json
from pathlib import Path
import re
import sys

from sd_verify_host_usage import check, require, one


def verify(root, name):
    folder = root / name

    def read(key):
        return json.loads((folder / (key + ".json")).read_bytes())

    spec = (root / "upstream/journey-runner-recovery-real.real.spec.ts").read_bytes()
    match = re.search(r"const prompt = `([^`]+)\$\{wait\s+\? '([^']+)'\s+: '([^']+)'\}`;", spec.decode())
    intro, ask, fail = match.groups()
    bound, ui, sub, trace = (read(k) for k in ("binding", "ui", "submitted", "trace"))
    sid = bound["sid"]
    runner = bound["runnerId"]
    waiting, positive = name == "wait", name == "healthy"
    prompt = intro.replace("${hostId}", runner) + (ask if waiting else fail)
    if positive:
        prompt = ("Use only Runner " + runner + " to run the harmless command printf 'sd-control'. "
                  "Return its actual output and exit code. Do not use another machine, delegate, or retry.")
    user = one([m for m in trace if m.get("role") == "user"], "question")
    require(sub["session"] == ui["session"] == read("setup")["sessions"][0] == sid
            and sub["specHash"] == hashlib.sha256(spec).hexdigest()
            and sub["prompt"] == prompt == user["content"], "session or prompt")
    require(bound["connected"] and bound["ready"] is positive
            and bound["policy"] == ("ask" if waiting else "fail")
            and bound["reason"] == ("ready" if positive else "dependency-unavailable"), "wrong fault")
    call = one([r["call"] for r in trace if r.get("event_type") == "chat.tool_call"], "one tool")
    message = one([r for r in trace if r.get("event_type") == "chat.tool_result"], "one result")
    output = json.loads(message["result"])
    command = "printf 'sd-control'" if positive else "printf 'runner-recovery-proof'"
    actual = json.loads(call["arguments"])["command"]
    if positive:
        # Independent diagnostic, not an upstream case. Check the extra formatting
        # command exactly, and keep its mismatch visible in the measured outcome.
        require(actual == command + r"; printf '\nEXIT:%d\n' $?", "unexpected control command")
    require(call["name"] == message["tool_name"] == "run_shell"
            and call["tool_call_id"] == message["tool_call_id"]
            and runner == output["runnerId"] and (positive or actual == command),
            "tool identity or arguments")
    requests = read("requests")
    probes = [("GET", "/health"), ("POST", "/execution-capability")]
    expected = probes * 2 + ([("POST", "/execute-shell")] if positive else [])
    require([(r["method"], r["path"]) for r in requests] == expected and bound["requests"] == 2
            and requests[1]["at"] <= bound["at"] < sub["at"] * 1000 <= requests[2]["at"]
            and read("closed")["closed"], "dispatch or registration mismatch")
    final = one([r for r in trace if r.get("event_type") == "chat.final"], "answer")
    done = one([r for r in trace if r.get("event_type") == "chat.request_completed"], "terminal")
    require(done["status"] == "success" and final["content"].strip() and ui["answer"].strip()
            and done["request_id"] == user["request_id"] == final["request_id"]
            and 0 < done["timestamp"] - sub["at"] < 240, "missing completion")
    events = list(map(json.loads, (folder/"meter.jsonl").read_bytes().splitlines()))
    turns = [e for e in events if e["event"] == "start" and e["stream"]]
    require(len(turns) == 2 and not turns[0]["protocol"] and "run_shell" in turns[0]["tools"]
            and all(e["model"] == "deepseek-flash" for e in turns), "wrong request stream")
    first, second = turns[1]["protocol"]
    require(first["name"] == "run_shell" and first["id"] == second["id"] == call["tool_call_id"]
            and json.loads(first["args"]) == json.loads(call["arguments"])
            and json.loads(second["result"]) == output, "model protocol diverges")
    if positive:
        require(output["success"] and output["exitCode"] == 0 and output["stdout"] == "sd-control\nEXIT:0\n"
                and output["sandbox"] == "bubblewrap" and output["networkPolicy"] == "none"
                and "sd-control" in ui["answer"], "control failed")
    else:
        require(output["error"] == "RUNNER_UNAVAILABLE" and output["reason"] == bound["reason"]
                and output["executed"] is False and output["retry"] is False
                and ("recovery" in output) == waiting, "unexpected recovery")
    if waiting:
        pending, reopened, clicked = (read(k) for k in ("pending", "reopened", "clicked"))
        decision = output["recovery"]
        key = "cancel_runner_" + decision["decisionId"] + "_" + decision["operationId"]
        require(decision["action"] == "cancel" and decision["operationId"] and decision["decisionId"]
                and pending["ids"] == reopened["ids"] == clicked["ids"] == [key]
                and pending["session"] == reopened["session"] == clicked["session"] == sid
                and pending["buttons"] == reopened["buttons"] == 1
                and pending["runner"] == reopened["runner"] == runner
                and 0 < pending["at"] - sub["at"] < 120
                and pending["at"] < reopened["at"] <= clicked["at"] < turns[1]["timestamp"]
                and 0 < done["timestamp"] - clicked["at"] <= 90, "lost or early decision")
    else:
        require(done["timestamp"] - sub["at"] <= 90, "terminal timeout")
    stats = check(folder)
    return dict(seconds=round(done["timestamp"] - sub["at"], 3), modelCalls=stats["session"]["calls_total"],
                policy=bound["policy"], dispatched=len(requests)-4, realCase=not positive,
                commandUnchanged=actual == command, strictPass=False)


if __name__ == "__main__":
    print(json.dumps({k: verify(Path(sys.argv[1]), k) for k in ("finish", "wait", "healthy")}, indent=2))
