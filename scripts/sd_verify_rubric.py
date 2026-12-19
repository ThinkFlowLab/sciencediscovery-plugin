"""Inspect recorded desktop rubric probes. No model calls, no CI pass inference."""
import hashlib
import json
import sys
from pathlib import Path


# Extracted from evolve-rubric.real.spec.ts at a9c6b3c4.
INPUTS = "4dc3b75bdf8a1ca4f47d0dc22a5532f59851164dc816bc660e57f62624584169"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def inspect(folder):
    def read(name):
        return json.loads((folder / name).read_bytes())

    check(hashlib.sha256((folder / "inputs.json").read_bytes()).hexdigest() == INPUTS,
          "unexpected case definition")
    inputs = read("inputs.json")
    sid, = read("setup.json")["sessions"]
    host = read("host.json")
    check(host["session_id"] == sid, "wrong session")
    trace = read("trace.json")
    prompts = [m for m in trace if m.get("role") == "user"]
    check(1 <= len(prompts) <= 3, "invalid turn count")
    executions = {e["request_id"]: e for e in host["executions"]}
    check(set(executions) == {m["request_id"] for m in prompts}, "execution mismatch")
    previous = None
    states = []
    for i, prompt in enumerate(prompts):
        rid = prompt["request_id"]
        check(prompt["content"] == inputs["continuation" if i else "q"], "changed prompt")
        check(executions[rid]["session_id"] == sid, "wrong execution")
        if previous:
            check(previous["status"] == "success" and
                  prompt["timestamp"] - previous["timestamp"] > 20, "early continuation")
        previous, = [m for m in trace if m.get("event_type") == "chat.request_completed"
                     and m.get("request_id") == rid]
        state = read(f"snapshot{i+1}.json")
        states.append(dict(chat=previous["status"], design=state["status"], id=state["id"],
                           frozen=state.get("rubric") == inputs["rubric"],
                           job=bool(state.get("job")), error=state.get("error")))
    results = {m["tool_call_id"]: m for m in trace if m.get("event_type") == "chat.tool_result"}
    called = []
    for item in trace:
        if "call" not in item:
            continue
        call = item["call"]
        result = results[call["tool_call_id"]]
        check(result["tool_name"] == call["name"] and
              result["request_id"] == item["request_id"], "mismatched tool receipt")
        args = json.loads(call["arguments"])
        called.append(dict(name=call["name"], skill=args.get("skill_name"),
                           mode=args.get("mode"), frozen=args.get("rubric") == inputs["rubric"]
                           if "rubric" in args else None))
    records = [json.loads(line) for line in (folder / "meter.jsonl").read_bytes().splitlines()]
    starts = {e["num"]: e for e in records if e["event"] == "start"}
    ends = {e["num"]: e for e in records if e["event"] == "end"}
    records = [e for e in records if e["event"] != "first"]
    check(starts.keys() == ends.keys() and len(records) == 2 * len(starts), "incomplete meter")
    for number, e in starts.items():
        end = ends[number]
        check(end["timestamp"] >= e["timestamp"] and end["usage"]["completion_tokens"] > 0,
              "no completed model response")
    running = folder / "inflight.json"
    if running.exists():
        probe = read("snapshot1.json")
        active = read("inflight.json")
        check(active["status"] == "running" and active["id"] == probe["id"]
              and active["rubric"] == probe["rubric"] == inputs["rubric"]
              and active["seed"] == probe["seed"], "inconsistent probe snapshots")
        receipts = [json.loads(m["result"]) for m in trace
                    if m.get("tool_name") == "get_evolve_run"]
        receipt = next(r for r in receipts if r["runId"] == probe["id"])
        check(receipt["status"] == probe["status"] and receipt["error"] == probe["error"]
              and receipt["evaluated"] == 0 and not probe.get("job"), "probe receipt mismatch")
        count = sum(not e["tools"] and e["frozenRubric"] and
                    e["timestamp"] < prompts[1]["timestamp"] for e in starts.values())
        check(count == probe["judgeRequests"] == 8, "inconsistent probe request count")
        states[0].update(probeRequests=count, evaluated=receipt["evaluated"])
    return dict(folder=folder.name, session=sid, turns=states, calls=called,
                modelRequests=len(starts), models=sorted({x["model"] for x in starts.values()}),
                rubricWithoutTools=sum(not e["tools"] and e["frozenRubric"] for e in starts.values()))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python3 sd_verify_rubric.py rubric228 rubric")
    print(json.dumps([inspect(Path(arg)) for arg in sys.argv[1:]], ensure_ascii=False, indent=2))
