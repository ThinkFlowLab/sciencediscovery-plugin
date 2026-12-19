"""Offline checks on the OpenEvolve evidence export. Never execute experiment code."""
import argparse
import hashlib
import json
from pathlib import Path


def require(value, message):
    if not value:
        raise ValueError(message)


def verify(folder):
    def load(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    run = load("run-summary.json")
    job = load("metrics.json")
    design = load("conversation.json")
    task = (folder / "task.txt").read_text(encoding="utf-8")
    reply = (folder / "continuation.txt").read_text(encoding="utf-8")
    require(job["id"] == run["job"]["id"], "different search")
    require(run["algorithm"] == "openevolve" and job["method"] == "open", "wrong algorithm")
    require((run["rounds"], run["workers"]) == (16, 4), "wrong plan")
    require(run["skill"] == "evolve-design", "missing design skill")
    require(len(design) == 12, "expected four turns in this adapter")
    for offset in range(0, len(design), 3):
        question, answer, terminal = design[offset:offset+3]
        require(question["role"] == "user" and question["content"] == (reply if offset else task),
                "changed input")
        require(answer["event_type"] == "chat.final" and terminal["event_type"] == "chat.request_completed",
                "incomplete turn")
        if offset:
            require(question["timestamp"] - design[offset-1]["timestamp"] >= 20, "premature confirmation")

    evaluation = load("archive-evaluation.json")
    diff = load("diff.json")
    require(evaluation["id"] == job["id"], "different archive")
    target = evaluation["panelCandidate"]
    require(target["nodeIndex"] == diff["index"] and target["contentHash"] == diff["sha"],
            "wrong panel candidate")
    require("".join(diff["lines"]).strip(), "empty rendered diff")
    archived = load("archive.json")
    sources = {n["index"]: n for n in archived}
    for n in sources.values():
        require(hashlib.sha256(n["text"].encode()).hexdigest() == n["sha"], "bad source hash")
    require(sources[diff["index"]]["sha"] == diff["sha"], "different panel source")
    artifact = (folder/"result/candidate.py.txt").read_bytes()
    require(sources[job["winner"]]["sha"] == hashlib.sha256(artifact).hexdigest(), "wrong version")
    repeat = load("recheck.json")
    require(repeat["runId"] == job["id"] and repeat["scores"] == job["test"], "holdout mismatch")

    calls, results = {}, {}
    for item in load("tools.json"):
        if item.get("event") == "chat.tool_call":
            key = item["tool_call_id"]
            require(key not in calls, "duplicate tool call")
            calls[key] = item["name"]
        if item.get("event") == "chat.tool_result":
            key = item["tool_call_id"]
            require(key not in results and calls.get(key) == item["name"], "unmatched tool result")
            result = results[key] = item["result"]
            if item["name"] == "get_evolve_run":
                for k, expected in {
                    "runId": run["id"], "jobId": job["id"], "status": "done",
                    "searchStatus": job["searchStatus"], "version": job["version"],
                    "selectedIndex": job["winner"], "modelCalls": job["calls"],
                    "attempts": job["attempts"], "split": run["split"],
                    "evaluated": len(job["nodes"])-1,
                }.items():
                    require(result[k] == expected, "tool mismatch " + k)
                require([result["holdout"][k] for k in ("baseline", "winner")] == job["test"],
                        "holdout tool mismatch")
                require("unscoredSources" not in result, "unexpected source in tool output")
                if job["searchStatus"] == "budget_exhausted":
                    blocked = job["blockedReservation"]
                    require(blocked == result["blockedReservation"], "tool reservation mismatch")
                    require(blocked["slots"] * blocked["perCall"] == blocked["required"]
                            and blocked["perCall"] == job["budget"]["maxTokensPerCall"]
                            and 0 <= blocked["remaining"] < blocked["required"], "wrong reservation")
            elif item["name"] == "get_evolve_budget":
                require(result["perCallCeiling"]["openevolve"] == 128000, "incorrect call budget")
    require(results.keys() == calls.keys(), "incomplete calls")
    require({"get_evolve_run", "get_evolve_budget"} <= set(calls.values()), "missing tool trace")
    return dict(scope="saved evidence only", job=job["id"], toolCalls=len(results),
                diffRows=len(diff["lines"]), archived=len(sources))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(verify(parser.parse_args().folder)))
