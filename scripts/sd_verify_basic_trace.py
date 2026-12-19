"""Recompute observations from the recorded L3 journeys, not CI pass verdicts."""
import json
import re
import sys
from pathlib import Path

CASES = ("response", "memory", "tool", "files", "artifact", "cancel")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(folder):
    name = folder.name
    setup = read(folder / "setup.json")
    marker = setup["marker"]
    if setup["name"] != name or not re.fullmatch(r"[A-Za-z0-9_-]+", marker):
        raise ValueError(f"{name}: invalid setup")
    trace = read(folder / "trace.json")
    meter = [json.loads(line) for line in (folder / "meter.jsonl").read_text().splitlines()]
    calls = [x for x in meter if x["event"] == "start" and x.get("stream")]
    users = [e for e in trace if e["role"] == "user"]
    ids = [u["request_id"] for u in users]
    turns = 2 if name in ("memory", "artifact", "cancel") else 1
    if len(calls) < turns or len(ids) != turns or len(set(ids)) != turns:
        raise ValueError(f"{name}: incomplete requests")

    def events(kind):
        return [e for e in trace if e.get("event_type") == "chat." + kind]

    terminal = events("request_completed")
    resumed = name == "workspace" and len(terminal) == 2 and (folder / "approval.json").is_file()
    if resumed:
        pause = read(folder / "waiting.json")
        approval = read(folder / "approval.json")
        final = read(folder / "host.json")
        expected = [(ids[0], "waiting_for_control"), (ids[0], "succeeded")]
        phases = [(x["request_id"], x["state"]) for f in (pause, final) for x in f["executions"]]
        if (phases != expected or terminal[0]["request_id"] != ids[0]
                or terminal[1]["request_id"] == ids[0]
                or not terminal[0]["timestamp"] <= approval["at"] <= terminal[1]["timestamp"]
                or approval["selected"] != "allow_once"
                or pause["session_id"] != final["session_id"] or final["session_id"] != setup["sessions"][0]
                or not any(x.get("event_type") == "chat.ask_user_question" for x in pause["history"])
                or not any(x.get("event_type") == "chat.final"
                           and x["request_id"] == terminal[1]["request_id"] for x in final["history"])):
            raise ValueError("Inconsistent approval and resumption evidence")
    elif [e["request_id"] for e in terminal] != ids:
        raise ValueError(f"{name}: missing or misordered terminal events")
    finals = [e["content"] for e in events("final") if e["request_id"] == terminal[-1]["request_id"]]
    # beta1 can emit a success transport event while the execution is still
    # waiting for approval. Do not treat the event as a final answer.
    waiting = name == "files" and not finals and (folder / "waiting.json").is_file()
    if len(finals) != 1 and not waiting:
        raise ValueError(f"{name}: expected one final response for last turn")
    answer = "" if waiting else finals[0]
    metered = {u["request_id"] for u in events("usage_summary")
               if min(u["usage"]["input_tokens"], u["usage"]["output_tokens"]) > 0}
    result = dict(
        session=setup["sessions"][0], terminal=[e["status"] for e in terminal],
        modelRequests=len(calls), skillsAvailable=any("skill_tool" in x["tools"] for x in calls),
        perRunUsage=all(i in metered for i in ids),
        finishWithin120=all(0 <= e["timestamp"] - u["timestamp"] <= 120
                            for e, u in zip(terminal, users)),
        toolCalls=[e["call"]["name"] for e in events("tool_call")],
    )
    if resumed:
        result.update(approval=approval["question"], resumed=True,
                      perRunUsage=all(e["request_id"] in metered for e in terminal),
                      finishWithin120=0 <= terminal[-1]["timestamp"] - users[0]["timestamp"] <= 120)
    if name == "response":
        result.update(ready="READY" in answer, streamed=any(
            x["event"] == "end" and x["num"] == calls[0]["num"] and calls[0]["tools"]
            and x.get("contentDeltas") and "stop" in x["finishReasons"] for x in meter))
    elif name == "memory":
        roles = calls[-1]["roles"]
        result.update(markerRecalled=marker in users[0]["content"] and marker in answer
                      and marker not in users[1]["content"],
                      reopened=(folder / "reopen-loaded.png").is_file(),
                      historyInRequest=roles[-1]["role"] == "user" and not roles[-1]["marker"]
                      and any(r["role"] == "user" and r["marker"] for r in roles[:-1]))
    elif name in ("tool", "files"):
        result.update(markerReported=marker in answer and marker not in users[0]["content"])
        if name == "tool":
            result.update(toolToModel=any(r["role"] == "tool" and r["marker"]
                                         for c in calls[1:] for r in c["roles"]),
                          runShell=any("run_shell" in n for n in result["toolCalls"]))
        else:
            if waiting:
                paused = read(folder / "waiting.json")
                current = read(folder / "runtime.json")

                def phase(record):
                    return next(x["state"] for x in record["executions"]
                                if x["work_kind"] == "chat_stream" and x["request_id"] == ids[0])

                result.update(finalAnswer=False, approval=read(folder / "approval.json")["question"],
                              executionState=phase(paused), afterCleanup=phase(current))
            initial = read(folder / "fixture.json")
            expected = initial["note.txt"].replace("status=draft", "status=final")
            result.update(byteCheck=expected != initial["note.txt"] and marker in expected
                          and (folder / "workspace/note.txt").read_bytes() == expected.encode()
                          and (folder / "workspace/untouched.txt").read_bytes()
                          == initial["untouched.txt"].encode())
    elif name == "workspace":
        paths = read(folder / "paths.json")
        before, after = (read(folder / (key + ".json")) for key in ("before", "after"))
        pair = [(e["call"]["name"], json.loads(e["call"]["arguments"]).get("file_path"))
                for e in events("tool_call")]
        write = ("write_file", "where.txt")
        result.update(
            sameProject=len(set(setup["sessions"])) == 2 and len(paths) == 2
            and [x["session_id"] for x in paths] == setup["sessions"]
            and all(x["project_id"] == setup["project_id"] for x in paths),
            projectId=setup["project_id"],
            distinctRoots=all(x["root"] for x in paths) and paths[0]["root"] != paths[1]["root"]
            and before["distinct"] and after["distinct"],
            usedRelativePath=write in pair and ("read_file", "where.txt") in pair[pair.index(write)+1:],
            byteCheck=before["selected"] == "before\n" and after["selected"] == marker + "\n"
            and before["neighbour"].startswith("NEIGHBOUR-")
            and after["neighbour"] == before["neighbour"],
        )
    elif name == "artifact":
        snapshots = read(folder / "snapshots.json")
        result.update(fileRetained=marker in (folder / "workspace" / (marker + ".md")).read_text(),
                      versionCount=snapshots["versionCount"], receipts=snapshots["receipts"],
                      deliveryCalled="send_file_to_user" in result["toolCalls"])
    elif name == "cancel":
        result.update(firstIn60=any(
            x["event"] == "first" and x["num"] == calls[0]["num"]
            and 0 <= x["timestamp"] - calls[0]["timestamp"] <= 60 for x in meter),
            cancelled=terminal[0]["status"] in ("cancelled", "canceled", "interrupted"),
            continued=terminal[1]["status"] == "success" and "READY" in answer)
        if (folder / "cancel.json").is_file():
            action = read(folder / "cancel.json")
            runtime = read(folder / "runtime.json")
            stream = [e for e in meter if e["num"] == calls[0]["num"]]
            first = next(e["timestamp"] for e in stream if e["event"] == "first")
            end = next(e["timestamp"] for e in stream if e["event"] == "end")
            result.update(
                firstSeconds=round(first - calls[0]["timestamp"], 3),
                accepted=action["result"].get("accepted") is True and first <= action["at"] < end,
                cancelledWithin30=terminal[0]["status"] == "cancelled"
                and 0 <= terminal[0]["timestamp"] - action["at"] <= 30,
                terminalSeconds=round(terminal[0]["timestamp"] - action["at"], 3),
                streamEndAfterCancelSeconds=round(end - action["at"], 3),
                completedTurnMetered=ids[-1] in metered,
                noQueuedOrRunning=runtime["is_processing"] is False
                and not any(e["active"] for e in runtime["dispatches"])
                and all(e["state"] in ("cancelled", "succeeded") for e in runtime["executions"])
                and {e["request_id"]: e["state"] for e in runtime["executions"]
                     if e["work_kind"] == "chat_stream"} == dict(zip(ids, ("cancelled", "succeeded"))),
            )
    return result


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent
    cases = CASES + (("workspace",) if (root / "workspace/trace.json").exists() else ())
    print(json.dumps({name: check(root / name) for name in cases}, indent=2))
