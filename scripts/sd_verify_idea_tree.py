"""Check a recorded L4 Idea Tree desktop replay without running research."""
import hashlib
import json
import math
import sys
from pathlib import Path

# journey-idea-tree-real.real.spec.ts at a9c6b3c404a31e07f565060b6f34fed5725d3d48
CASE = "5eaa41650fac14b15f5db4d925f00672641c2a5887fb69380448e3d9c89db1c6"


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def verify(folder):
    def read(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    def rows(name):
        return [json.loads(row) for row in (folder / (name + ".jsonl")).read_bytes().splitlines()]

    require(hashlib.sha256((folder / "inputs.json").read_bytes()).hexdigest() == CASE, "case changed")
    question = read("inputs")["q"]
    trace = read("trace")
    users = [m for m in trace if m.get("role") == "user"]
    require([m["content"] for m in users] == ["/idea-tree 研究参数：水处理材料 快速", question],
            "unexpected question or intervention")
    sid, = read("setup")["sessions"]
    host = read("host")
    require(host["session_id"] == sid and
            {e["request_id"] for e in host["executions"] if e["state"] == "succeeded"} ==
            {m["request_id"] for m in users}, "host receipts")
    calls = [m for m in trace if "call" in m]
    require([m["call"]["name"] for m in calls] == ["create_idea_research"], "unexpected tools")
    call, = calls
    result, = [m for m in trace if m.get("event_type") == "chat.tool_result"]
    require(call["request_id"] == users[1]["request_id"] == result["request_id"]
            and call["call"]["tool_call_id"] == result["tool_call_id"]
            and result["tool_name"] == "create_idea_research", "unmatched tool")
    initial = read("initial")
    require(initial["researchCount"] == 0 and initial["name"] == "主问题"
            and initial["template"] == "水处理材料" and initial["width"] == 1, "initial settings")
    rid = read("created")["research"]["id"]
    require(f'"researchId": "{rid}"' in result["result"], "research ID mismatch")
    require(read("created")["at"] - users[1]["timestamp"] <= 600, "created too late")
    for label in ("created", "launched", "terminal", "reloaded"):
        snap = read(label)
        r = snap["research"]
        require(snap["researchCount"] == snap["branchCount"] == 1 and r["id"] == rid, label)
        require(r["objective"] == question.removeprefix("/idea-tree "), "changed task")
        settings = r["settings"]
        require(settings["templateId"] == "water-treatment-materials/v1"
                and settings["explorationIntensity"] == "quick", "changed parameters")
        material = json.loads(r["materials"])
        require(not any(material.get(k) for k in ("citations", "retrieved", "evidence", "lookup")),
                "unexpected materials")
    terminal = read("terminal")
    require(terminal["at"] - read("launched")["at"] <= 1800, "exceeded run budget")
    r = terminal["research"]
    require(r["status"] == "completed" and read("reloaded")["research"] == r, "reload mismatch")
    candidates = [n for n in r["nodes"] if n["kind"] == "candidate"]
    scores = {n["id"]: n["score"] for n in candidates if type(n["score"]) in (float, int)
              and math.isfinite(n["score"]) and isinstance(n.get("insight"), str)
              and n["insight"].strip()}
    require(scores, "no scored candidate with insight")
    progress = rows("progress")
    require(all(e["id"] == rid for e in progress) and progress[-1]["status"] == "completed",
            "unexpected progress")
    meter = rows("meter")
    starts = {e["num"]: e for e in meter if e["event"] == "start"}
    ends = {e["num"]: e for e in meter if e["event"] == "end"}
    require(starts and starts.keys() == ends.keys() and
            all(e["event"] in ("start", "first", "end") for e in meter)
            and all(e["usage"]["completion_tokens"] > 0 for e in ends.values()), "model receipts")
    require(all(e["model"] == r["modelId"] for e in starts.values()), "model mismatch")
    ui = read("reload")
    require(ui["sid"] == sid and ui["nav"][-1]["type"] == "reload" and ui["nav"][-1]["load"] > 0,
            "missing desktop navigation receipt")
    require(terminal["at"] < ui["at"] <= read("reloaded")["at"]
            and "研究思路树\n已完成" in ui["tree"] and r["objective"] in ui["tree"]
            and f"节点\n{len(r['nodes'])}\n累计模型请求\n{r['calls']}" in ui["tree"],
            "missing restored board")
    worker = [e["num"] for e in starts.values() if not e["tools"]]
    require(r["calls"] == len(worker), "request count mismatch")
    if r.get("usageKnown"):
        require(r["tokens"] == sum(ends[i]["usage"]["total_tokens"] for i in worker),
                "token mismatch")
    return dict(session=sid, research=rid, status=r["status"], rounds=r["round"],
                nodes=len(r["nodes"]), candidates=len(candidates), scored=scores,
                model=r["modelId"], requests=len(starts), withoutTools=sum(not e["tools"]
                for e in starts.values()), seconds=round(terminal["at"] - users[1]["timestamp"], 2),
                reloadMatched=True, extraConfirmation=True)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), ensure_ascii=False, indent=2))
