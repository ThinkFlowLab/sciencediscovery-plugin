"""Check the single-turn PUCT regression record without executing any model code."""
import hashlib
import json
import sys
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(root):
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    previous = {row["call"]["tool_call_id"]: row["call"]["arguments"]
                for row in read("before/trace.json")
                if row.get("call", {}).get("name") == "create_evolve_run"}
    replay = read("replayed.json")
    require(len(previous) == len(replay) == 5
            and set(previous) == {r["call"] for r in replay}, "missing rejected call")
    for row in replay:
        raw = previous[row["call"]].encode()
        require(hashlib.sha256(raw).hexdigest() == row["argumentSha"]
                and row["reachedDesign"] is True, "replay record mismatch")

    events = read("puct/trace.json")
    calls = [row["call"] for row in events if "call" in row]
    names = [c["name"] for c in calls]
    require("skill_tool" in names and "get_evolve_budget" in names
            and names.count("create_evolve_run") == 1, "agent calls")
    create = names.index("create_evolve_run")
    require(names.index("skill_tool") < create and names.index("get_evolve_budget") < create
            and json.loads(calls[names.index("skill_tool")]["arguments"])["skill_name"]
            == "evolve-design", "skill selection or call order")
    args = json.loads(calls[create]["arguments"])
    require(args.get("designProgram") is True and args["expansions"] == 1
            and args["algorithm"] == "puct" and args["direction"] == "minimize"
            and args["metric"] == "mean_absolute_error", "scoring or budget mismatch")

    states = [read("puct/" + name + ".json") for name in
              ("checkpoint1", "checkpoint2", "checkpoint3", "dispatch", "finished")]
    run_id = states[0]["id"]
    require([s["step"] for s in states] == [1, 2, 3, 4, 4]
            and [s["status"] for s in states[:4]] == ["design"] * 3 + ["running"],
            "checkpoint order")
    for s in states:
        require(s["id"] == run_id and s["kind"] == "program" and s["algorithm"] == "puct"
                and s["skill"] == "evolve-design" and s["local"] is False
                and s["rounds"] == s["workers"] == 1 and s["draft"] == states[0]["draft"]
                and all(s["draft"][k] == s[k] == args[k] for k in ("metric", "direction")),
                "experiment changed")
    require("probe" not in states[0] and states[1]["probe"]["runtimeVersion"] == "0.9.226"
            and states[2]["writerRoute"].get("name") == "deepseek-flash",
            "baseline or model selection")
    meter = [json.loads(line) for line in
             (root / "puct/meter.jsonl").read_text(encoding="utf-8").splitlines()]
    starts = {r["num"]: r for r in meter if r["event"] == "start"}
    ends = {r["num"]: r for r in meter if r["event"] == "end"}
    require(starts.keys() == ends.keys() and all(
        row["model"] == "deepseek-flash" and ends[i]["usage"]["completion_tokens"] > 0
        for i, row in starts.items()), "missing model usage")
    require(any(not r.get("stream") and r.get("containsDesignSkill") for r in starts.values()),
            "no metered design call")

    job = read("puct/job.json")
    version = read("puct/version.json")
    require(states[-1]["status"] == "done" and job["method"] == "puct"
            and job["service"] == "sdresearch.evolve_run" and job["searchStatus"] == "succeeded"
            and job["calls"] == 1 and job["provider"] == "model" and job["winner"] == 1
            and job["runtimeVersion"] == "0.9.226", "missing completed model run")
    engine = [r["event"] for r in job["engineEvents"]]
    require([r["type"] for r in engine] == [
        "seeded", "expanded", "evaluated", "merged", "search_finished"
    ] and engine[-1]["bestNodeIndex"] == 1, "engine sequence")
    baseline, winner = job["nodes"]
    for i, node in enumerate((baseline, winner)):
        sha = hashlib.sha256(node["text"].encode()).hexdigest()
        require(sha == node["sha"] and engine[i]["codeHash"] == "sha256:" + sha
                and node["test"] == job["test"][i], "node content mismatch")
    require(winner["provider"] == "model" and version["file"] == "candidate.py"
            and winner["sha"] == version["sha"] and version["text"] == winner["text"]
            and baseline["text"] == states[0]["draft"]["baseline"]
            and baseline["probeValue"] == states[1]["probe"]["value"]
            and winner["test"] < baseline["test"], "artifact or measurement mismatch")

    users = [r["content"] for r in events if r.get("role") == "user"]
    require(len(users) == 5 and users[0] == (root / "puct/task.txt").read_text(encoding="utf-8")
            and users[1:4] == ["确认检查点1", "确认检查点2", "确认检查点3"]
            and [r["status"] for r in events if r.get("event_type") == "chat.request_completed"]
            == ["success"] * 5, "unexpected turns")
    results = [r for r in events if r.get("event_type") == "chat.tool_result"]
    require([r["tool_name"] for r in results] == names
            and set(names[create + 1:]) == {"get_evolve_run", "get_evolve_budget"},
            "missing tool result or progress query")
    created = results[create]["result"]
    report = json.loads(results[names.index("get_evolve_run")]["result"])
    require(run_id in created and report["runId"] == run_id and report["jobId"] == job["id"]
            and report["status"] == "done" and report["evaluated"] == 1
            and report["holdout"]["baseline"] == baseline["test"]
            and report["holdout"]["winner"] == winner["test"], "readback mismatch")
    return dict(run=run_id, calls=names, holdout=job["test"], version=version["sha"])


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1])), ensure_ascii=False, indent=2))
