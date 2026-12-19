"""Offline regression witness for the 0.9.242 DRB-59 failure, not a quality judge."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from sd_verify_host_usage import one, require


def verify(root):
    folder = root / "drb59"

    def read(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    sub, ui, replay, audit, host, trace = map(read, ("submitted", "ui", "reopened", "audit", "host", "trace"))
    sid = read("setup")["sessions"][0]
    spec = (root / "upstream/deepresearchbench.real.spec.ts").read_bytes()
    user = one([m for m in trace if m.get("role") == "user"], "user input")
    prompt = (folder / "prompt.txt").read_bytes()
    require(sha256(spec).hexdigest() == sub["specHash"] ==
            "da93ef79ede7559df7337791eecb5678964bbf9c3bef5e199fa2cc7a11e4bb89"
            and sha256(prompt).hexdigest() == "3fde45195aa912f5d558398a27054ac5491470d9f7bc25baf90b7b5506fc981f"
            and prompt.decode() == sub["prompt"] == user["content"], "upstream task or budget changed")
    require(sid == sub["session"] == ui["session"] == replay["session"] == audit["session"]
            == host["session_id"] == host["session_usage"]["session_id"], "mixed sessions")
    run = one(host["executions"], "chat run")
    require(host["status"] == "done" and run["state"] == "succeeded"
            and run["request_id"] == user["request_id"] and not run["cancellation_requested"], "host status")

    def events(kind, source=trace):
        return [m for m in source if m.get("event_type") == "chat." + kind]

    terminals = events("request_completed")
    elapsed = terminals[-1]["timestamp"] - sub["at"]
    require(0 < elapsed < 7200 and len(terminals) == 3 and all(t["status"] == "success" for t in terminals),
            "unexpected lifecycle")
    messages = host["history"]
    require(len(events("ask_user_question", messages)) == len(audit["approvals"]) == 2, "approval count")
    calls = [m["call"] for m in events("tool_call")]
    names = Counter(c["name"] for c in calls)
    results = {m["tool_call_id"]: m for m in events("tool_result")}
    require(len(results) == len(calls) == len(events("tool_result", messages)) == len(events("tool_call", messages))
            and set(results) == {m["tool_call_id"] for m in events("tool_result", messages)}
            and all(results[c["tool_call_id"]]["tool_name"] == c["name"] for c in calls), "tool linkage")
    for i, approval in enumerate(audit["approvals"]):
        click = read(f"allow{i+1}")
        call = one([c for c in calls if c["tool_call_id"] == approval["call"]], "approved read")
        require(call["name"] == "read_file" and results[approval["call"]]["success"]
                and Path(json.loads(call["arguments"])["file_path"]).name == click["file"] == approval["file"]
                and click["session"] == sid and click["action"] == "allow_once"
                and approval["at"] <= click["clicked"] < terminals[i+1]["timestamp"], "authorization")
    child = one(audit["children"], "researcher")
    require(names["subagent_spawn"] == 1 and names["subagent_wait"] == 2 and names["subagent_send_input"] == 1
            and child["id"].startswith(sid + "_sub_") and all(m["subagent_id"] == child["id"]
            for m in audit["childUpdates"]) and audit["childUpdates"][-1]["status"] == "idle"
            and all(c["name"] not in ("subagent_spawn", "task_tool") for c in child["calls"])
            and {c["tool_call_id"] for c in child["calls"]} == {r["id"] for r in child["results"]}, "child linkage")

    meter = list(map(json.loads, (folder / "meter.jsonl").read_bytes().splitlines()))
    streams = [e for e in meter if e["event"] == "start" and e["stream"]]
    main = [e for e in streams if "search_literature" in e["tools"]]
    other = [e for e in streams if e not in main]
    totals = host["session_usage"]
    for group, key in ((main, "main"), (other, "others")):
        stats = totals[key]
        ends = [one([e for e in meter if e["event"] == "end" and e["num"] == s["num"]], "model end")
                for s in group]
        require(len(group) == stats["calls_total"] > 0 and all(s["model"] == "deepseek-flash" for s in group)
                and all(e["finishReasons"] for e in ends)
                and sum(e["usage"]["prompt_tokens"] for e in ends) == stats["input_tokens"]
                and sum(e["usage"]["completion_tokens"] for e in ends) == stats["output_tokens"], "usage")
    require(sum(m["usage"]["total_tokens"] for m in events("usage_summary", messages)) ==
            totals["main"]["input_tokens"] + totals["main"]["output_tokens"], "history usage")
    require(len(main[-2]["roles"]) == 28 and [m["role"] for m in main[-1]["roles"]] == ["system", "user"]
            and main[-2]["protocol"] and not main[-1]["protocol"], "resume context changed")
    queries = [results[c["tool_call_id"]]["retrieval"] for c in calls if c["name"] == "search_literature"]
    require(len(queries) == 7 and all(q["rows"] for q in queries[:5])
            and all("五次文献" in q["error"] for q in queries[5:]), "search failure changed")
    pages = [r["result"] for r in results.values() if r["tool_name"] == "fetch_webpage"]
    failure = "没有收到具体的问题或任务内容"
    require(failure in events("final")[-1]["content"] and failure in ui["answer"] == replay["answer"]
            and terminals[-1]["timestamp"] <= ui["time"] < replay["time"] and not names["declare_artifact"]
            and audit["workspace"] == audit["versions"] == audit["outputs"] == [], "expected missing report")
    return dict(case="DRB-59", seconds=round(elapsed, 3), main=totals["main"], child=totals["others"],
                mainTools=names, childTools=Counter(c["name"] for c in child["calls"]),
                searchRequests=len(queries), rows=sum(len(q["rows"]) for q in queries),
                searchRejected=2, page403=sum("HTTP 403" in p for p in pages),
                pageBudget=sum("budget_exhausted" in p for p in pages),
                finalContextMessages=len(main[-1]["roles"]), approvals=len(audit["approvals"]),
                delivery="failed", race="not_run", fact="not_run", strictPass=False)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), indent=2))
