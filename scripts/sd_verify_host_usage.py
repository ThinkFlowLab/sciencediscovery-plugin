"""Compare WorkSwarm history.get, session.get_metadata and metered chat calls.

Run against one or more evidence directories for completed L3 chat journeys.
This checks accounting only. It makes no upstream CI pass decision.
"""
import json
import sys
from pathlib import Path


def require(test, detail):
    if not test:
        raise ValueError(detail)


def one(rows, label):
    require(len(rows) == 1, f"Expected exactly one {label}, found {len(rows)}")
    return rows[0]


def check(folder):
    def read(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    host = read("host.json")
    trace = read("trace.json")
    sid = read("setup.json")["sessions"][0]
    meter = [json.loads(line) for line in
             (folder / "meter.jsonl").read_text(encoding="utf-8").splitlines()]
    totals = host["session_usage"]
    require(sid == host["session_id"] == totals["session_id"]
            and host["status"] == "done" and not host.get("has_more"), "incomplete session")
    ids = [x["request_id"] for x in trace if x["role"] == "user"]
    require(ids and len(ids) == len(set(ids)), "invalid user request ids")
    require(set(ids) == {x["request_id"] for x in host["executions"]},
            "unexpected or missing chat execution")
    streams = [x for x in meter if x["event"] == "start" and x["stream"] and x["tools"]]
    used = set()
    results = {}
    for rid in ids:
        run = one([x for x in host["executions"] if x["request_id"] == rid], "execution")
        require(run["session_id"] == sid and run["work_kind"] == "chat_stream"
                and run["state"] == "succeeded" and not run["cancellation_requested"],
                "incomplete chat execution")

        def events(name, source=trace):
            return [x for x in source if x.get("request_id") == rid and
                    x.get("event_type") == "chat." + name]

        begin = one([x for x in trace if x.get("role") == "user"
                     and x["request_id"] == rid], "user message")
        terminal = one(events("request_completed"), "terminal")
        elapsed = terminal["timestamp"] - begin["timestamp"]
        require(terminal["status"] == "success" and 0 <= elapsed <= 120, "run status or deadline")
        persisted = one(events("usage_summary", host["history"]), "persisted usage")["usage"]
        require(persisted == one(events("usage_summary"), "usage")["usage"],
                "live and persisted usage differ")
        starts, ends = events("llm_call_start"), events("llm_call_end")
        require(starts and len(starts) == len(ends), "missing LLM events")
        counts = [0, 0]
        for start, end in zip(starts, ends):
            # These are asynchronous chat events. A model HTTP request may
            # reach the proxy before the host logs its llm_call_start.
            # Require a unique overlapping stream inside the same user turn.
            candidates = []
            for stream in streams:
                done = one([x for x in meter if x["event"] == "end" and x["num"] == stream["num"]],
                           "metered end")
                if (begin["timestamp"] <= stream["timestamp"] <= done["timestamp"] <= terminal["timestamp"]
                        and max(start["timestamp"], stream["timestamp"])
                        < min(end["timestamp"], done["timestamp"])):
                    candidates.append((stream, done))
            call, finish = one(candidates, "overlapping metered stream")
            number = call["num"]
            require(number not in used, "duplicate stream")
            used.add(number)
            require(finish["timestamp"] >= call["timestamp"] and finish.get("finishReasons"),
                    "missing model terminal")
            for i, key in enumerate(("prompt_tokens", "completion_tokens")):
                counts[i] += finish["usage"][key]
        require(min(counts) > 0 and counts == [persisted["input_tokens"], persisted["output_tokens"]],
                "provider usage differs from host")
        results[rid] = dict(seconds=round(elapsed, 3), calls=len(starts),
                            input_tokens=counts[0], output_tokens=counts[1])

    require(len(used) == len(streams) == totals["main"]["calls_total"] > 0,
            "unassigned stream or incorrect invocation count")
    for k in ("input_tokens", "output_tokens"):
        require(sum(r[k] for r in results.values()) == totals["main"][k],
                "session totals do not match completed runs")
    return dict(runs=results, session=totals["main"],
                otherRequests=sum(1 for r in meter if r["event"] == "start") - len(used))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Specify at least one completed case directory")
    print(json.dumps({p: check(Path(p)) for p in sys.argv[1:]}, indent=2))
