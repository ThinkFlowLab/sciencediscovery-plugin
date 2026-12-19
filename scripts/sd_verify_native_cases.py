"""Check log evidence for public desktop replays. No overall CI verdict."""
import json
from pathlib import Path
import sys

import sd_verify_basic_trace as basic
from sd_verify_host_usage import check as usage, one, require
from sd_verify_pong import check as pong


def read(folder, name):
    return json.loads((folder / (name + ".json")).read_text(encoding="utf-8"))


def meter(folder):
    return [json.loads(line) for line in (folder / "meter.jsonl").read_text(encoding="utf-8").splitlines()]


def connectivity(folder):
    probe = one(list(read(folder, "rpc").values()), "model probe")
    ui = read(folder, "ui")
    start, end = meter(folder)
    require(probe["method"] == "config.validate_model" and probe["ok"] is True
            and probe["inPayload"] and probe["model"] == ui["model"] == start["model"],
            "wrong model or unsuccessful host response")
    require(start["event"] == "start" and end["event"] == "end" and start["num"] == end["num"]
            and probe["sent"] <= start["timestamp"] <= end["timestamp"] <= probe["response"] <= ui["time"]
            and probe["response"] - probe["sent"] <= 45, "missing or late model probe")
    require(ui["text"] == "连接测试通过" and (folder / "toast.png").stat().st_size > 0
            and end["usage"]["completion_tokens"] > 0, "no visible success or provider usage")
    return dict(model=ui["model"], visible=ui["text"], usage=end["usage"],
                seconds=round(probe["response"] - probe["sent"], 3))


def command(folder):
    rows = read(folder, "trace")
    setup = read(folder, "setup")
    marker = setup["marker"]
    filename = "command-input.txt" if folder.name == "tool" else "permission-input.txt"
    inputs = folder / ("workspace" if folder.name == "tool" else "smoke-verified")
    require((inputs / filename).read_bytes() == (marker + "\n").encode(), "fixture drift")
    question = one([r for r in rows if r["role"] == "user"], "user message")
    require(marker not in question["content"] and filename in question["content"], "marker in prompt")
    calls = [x["call"] for x in rows if x.get("event_type") == "chat.tool_call"]
    require([c["name"] for c in calls] == ["run_shell", "bash"], "wrong host chain")
    require(len({c["tool_call_id"] for c in calls}) == 2, "duplicate call id")
    for c in calls:
        require(json.loads(c["arguments"]) == {"command": "cat " + filename}, "command drift")
        result = one([x for x in rows if x.get("event_type") == "chat.tool_result"
                      and x.get("tool_call_id") == c["tool_call_id"]], "tool result")
        require(result["success"] and result["tool_name"] == c["name"] and marker in result["result"]
                and "Exit Code: 0" in result["result"], "missing executed output")
    streams = [x for x in meter(folder) if x["event"] == "start" and x["stream"] and x["tools"]]
    first, follow = streams
    require("run_shell" in first["tools"] and not any(r["marker"] for r in first["roles"]),
            "missing tool or leaked marker")
    require(any("run_shell" in r["calls"] for r in follow["roles"] if r["role"] == "assistant")
            and any(r["marker"] for r in follow["roles"] if r["role"] == "tool"),
            "missing tool round trip")
    final = one([x for x in rows if x.get("event_type") == "chat.final"], "answer")
    require(marker in final["content"], "answer does not contain marker")
    return dict(marker=marker, modelCalled="run_shell", host="bash",
                permissionQuestion=any(x.get("event_type") == "chat.ask_user_question"
                                       for x in read(folder, "host")["history"]))


def stop(folder):
    run = one(read(folder, "host")["executions"], "stopped execution")
    rows = read(folder, "trace")
    terminal = one([x for x in rows if x.get("event_type") == "chat.request_completed"], "terminal")
    require(terminal["request_id"] == run["request_id"] and run["session_id"] == read(folder, "setup")["sessions"][0],
            "different requests")
    return dict(execution=run["state"], history=terminal["status"],
                stopRequested=run["cancellation_requested"], bothCancelled=run["state"] == terminal["status"] == "cancelled")


def check(root):
    return dict(pong=pong(root / "pong"), models=connectivity(root / "models"),
                tool=command(root / "tool"), permission=command(root / "approval"),
                workspace=basic.check(root / "workspace"), stop=stop(root / "cancel"),
                upload=read(root / "upload", "observed"),
                accounting={name: usage(root / name) for name in ("tool", "approval", "workspace", "pong")})


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1] if len(sys.argv) > 1 else ".")), ensure_ascii=False, indent=2))
