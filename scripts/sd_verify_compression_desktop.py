"""Audit archived compression failure and separate fixture regression. Never execute artifacts."""
import hashlib
import json
import sys
from pathlib import Path


def require(check, reason):
    if not check:
        raise ValueError(reason)


def verify(root):
    def read(name):
        return json.loads((root / "compress232" / (name + ".json")).read_bytes())

    def sha(data):
        return hashlib.sha256(data).hexdigest()

    # Frozen extraction from the compression spec and tutorial at a9c6b3c4.
    require(sha((root / "compress232/inputs.json").read_bytes()) ==
            "afac021f16aa5d38341f31dc4900bb12305d8d5a1af2f90761a9f0ce482b98cd", "input")
    inputs, trace, host = read("inputs"), read("trace"), read("host")
    users = [e for e in trace if e.get("role") == "user"]
    require([e["content"] for e in users] == [inputs["q"]] + [inputs["confirmation"]] * 3,
            "user messages")
    requests = {e["request_id"] for e in users}
    require(len(requests) == 4 and read("setup")["sessions"] == [host["session_id"]] and
            requests == {e["request_id"] for e in host["executions"] if e["state"] == "succeeded"},
            "host executions")
    require(not any(e.get("event_type") == "chat.tool_call" for e in trace), "unexpected Agent tool")
    final, draft = read("final"), read("draft")
    for i, state in enumerate([read("step1"), read("step2"), read("step3"), final], 1):
        require(state["step"] == i and state["id"] == final["id"] and
                state["status"] == ("failed" if i == 4 else "design"), "checkpoint")
        require(state["algorithm"] == "puct" and state["kind"] == "program" and
                (state["workers"], state["rounds"]) == ((1, 3) if i == 1 else (4, 16))
                and not state["local"], "budget")
        require(state["skill"] == "evolve-design" and
                state["skillSha"] == sha((root / "compress232/design-skill.txt").read_bytes()), "skill")
        for key in ("baseline", "evaluator"):
            require(state[key + "Sha"] == sha(draft[key].encode()), key)
    require(final["probe"]["backend"] == "bwrap" and final["probe"]["runtimeVersion"] == "0.9.232"
            and final["generation"]["thinking"] == "enabled" and
            final["generation"]["thinkingEffort"] == "low", "runtime")
    require(final["error"] == "候选过长。" and [e["index"] for e in final["progress"]] == [0]
            and "已评估 0 / 16" in trace[-2]["content"], "failed run must not become a pass")
    meter = [json.loads(line) for line in (root / "compress232/meter.jsonl").read_bytes().splitlines()]
    starts = [e for e in meter if e["event"] == "start"]
    require(len(starts) == 5 and starts[0]["containsDesignSkill"] and
            all(e["stream"] and e["effort"] == "low" for e in starts[1:]), "live calls")
    require({e["num"] for e in starts} == {e["num"] for e in meter if e["event"] == "end"}
            and all(e["model"] == final["model"] for e in starts), "meter")
    test = json.loads((root / "regression/mixed_host233.json").read_bytes())
    require(test["scope"] == "scripted model regression only" and test["model"] == "fixture"
            and test["runtimeVersion"] == "0.9.233" and test["runtimeChannel"] == "host"
            and test["method"] == "puct" and test["searchStatus"] == "succeeded", "fixture scope")
    events = [e["event"] for e in test["engineEvents"]]
    expansions = [e for e in events if e["type"] == "expanded"]
    invalid = {e["nodeIndex"] for e in expansions if not e["valid"]}
    scored = {e["nodeIndex"] for e in events if e["type"] == "evaluated"}
    require(len(expansions) == test["calls"] == test["attempts"] == 16 and
            len(invalid) == test["oversizedReplies"] == 2 and test["peakRequestBatch"] == 4 and
            test["modelTokens"] == 16 * 11, "fixture counters")
    require(len(scored) == 14 and not scored.intersection(invalid) and
            scored | invalid == set(range(1, 17)) and
            all(e["score"] is None and not e.get("codeHash") for e in expansions if not e["valid"]),
            "rejected fixture was scored")
    return dict(realDesktop=dict(version="0.9.232", status="failed", evaluated=0, run=final["id"],
                                 reason=final["error"], modelRequests=len(starts)),
                scriptedRegression=dict(version="0.9.233", evaluated=len(scored), rejected=len(invalid)),
                strictPass=False)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), ensure_ascii=False, indent=2))
