"""Check pinned basic-journey inputs and observable outcomes in a desktop export.

No model calls, writes or imports from the archive. A positive observation here
does not imply the upstream fixture or the complete E2E suite passed.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

import sd_verify_basic_trace as basic
import sd_verify_host_usage as accounting

SPEC_SHA = "390913215348724f52207fad2b833578cfa40a2d87a51f3dd9f793eb413f2d46"
INDICES = {"response": [8], "tool": [0], "files": [1], "memory": [2, 3],
           "workspace": [4], "artifact": [5, 6], "cancel": [None, 7]}


def expected(spec, name, marker):
    raw = spec.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SPEC_SHA:
        raise ValueError("Expected journey-basic-real-api at a9c6b3c4")
    if not re.fullmatch(r"probe-[a-f0-9]{8}", marker):
        raise ValueError("Not a generated probe marker")
    source = raw.decode()
    suffix = re.search(r"\$\{prompt\}( Keep the final answer[^\x60]+)", source)[1]
    messages = re.findall(r"await submit\(['\x60]([^'\x60]+)['\x60]", source)
    cancel = re.search(r"sendUserMessage\(page,fixture!.session.id,'(Write a long numbered list[^']+)'", source)[1]
    return [cancel if i is None else messages[i].replace("$" + "{marker}", marker) + suffix
            for i in INDICES[name]]


def check(folder, spec):
    name = folder.name

    def read(key):
        return json.loads((folder / (key + ".json")).read_bytes())

    setup = read("setup")
    trace = read("trace")
    users = [row for row in trace if row.get("role") == "user"]
    if [r["content"] for r in users] != expected(spec, name, setup["marker"]):
        raise ValueError(f"{name}: submitted prompt differs from pinned spec")
    if any(not (folder / f"input{i}.png").is_file() for i in range(len(users))):
        raise ValueError(f"{name}: no desktop input evidence")
    measurements = basic.check(folder)
    measurements.update(exactPrompt=True, strictCI=False)
    # A captured desktop can lag the editable value. Never count a repeated
    # frame as independent visual evidence of the next prompt.
    inputs = [(folder / f"input{i}.png").read_bytes() for i in range(len(users))]
    interrupted = folder / "after-interrupt.png"
    measurements["duplicateInputFrame"] = (
        len(set(inputs)) != len(inputs)
        or (interrupted.is_file() and interrupted.read_bytes() in inputs)
    )
    meter = [json.loads(line) for line in (folder / "meter.jsonl").read_bytes().splitlines()]
    streams = [x for x in meter if x["event"] == "start" and x["stream"] and x["tools"]]
    measurements.update(
        planToolsAvailable=any("todo_create" in x["tools"] for x in streams),
        delegationAvailable=any("subagent_spawn" in x["tools"] for x in streams),
        unexpectedDelegationOrSearch=bool(set(measurements["toolCalls"]) & {
            "subagent_spawn", "task_tool", "paid_search", "web_search", "fetch_webpage"}),
    )
    host = read("host")
    if host["session_id"] != setup["sessions"][0]:
        raise ValueError(f"{name}: inconsistent host identity")
    if name == "cancel":
        stopped = read("at-stop")
        run, = [x for x in stopped["executions"] if x["work_kind"] == "chat_stream"]
        first = users[0]["request_id"]
        persisted, = [x for x in host["executions"] if x["request_id"] == first]
        if run["request_id"] != first or run["session_id"] != host["session_id"]:
            raise ValueError("Cancelled a different execution")
        measurements.update(
            executionCancelled=run["state"] == persisted["state"] == "cancelled"
            and run["cancellation_requested"] is True,
            cancellationMismatch=persisted["state"] == "cancelled" and any(
                r["request_id"] == first and r.get("event_type") == "chat.request_completed"
                and r.get("status") == "success" for r in trace),
            answerAfterInterrupt=any(r["request_id"] == first and r.get("event_type") == "chat.final"
                                     and r["timestamp"] >= read("cancel")["at"] for r in trace),
        )
    else:
        measurements["meteredCalls"] = accounting.check(folder)["session"]["calls_total"]
    if name == "tool":
        measurements["runShellInModelHistory"] = any(
            "run_shell" in role["calls"] and role["role"] == "assistant"
            for request in streams for role in request["roles"])
        measurements["exactCommand"] = any(
            row["call"]["name"] == "run_shell"
            and json.loads(row["call"]["arguments"]).get("command") == "cat command-input.txt"
            for row in trace if "call" in row)
    if name == "artifact":
        version = read("before")
        data = (folder / "workspace" / (setup["marker"] + ".md")).read_bytes()
        measurements["retainedVersion"] = version == read("after") == read("reopened")
        measurements["readerExact"] = (
            version["file"] == setup["marker"] + ".md" and version["text"] == read("ui")["readerText"]
            and data == version["text"].encode() and version["sha"] == hashlib.sha256(data).hexdigest())
    return measurements


def audit(root, spec):
    results = {name: check(root / name, spec) for name in INDICES}
    if len({r["session"] for r in results.values()}) != len(results):
        raise ValueError("Reused session")
    return results


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
