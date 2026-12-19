"""Inspect an exported PUCT-COMPRESS desktop run. Never run code from an archive."""
import ast
import hashlib
import json
import math
import random
import sys
from pathlib import Path


def require(condition, label):
    if not condition:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def review(root, summary):
    """Check the pinned judge's input fingerprint, including JSON serialization order."""
    score = root / "score"
    card = json.loads((score / "llm-scorecard.json").read_bytes())
    require(card["gating"] is False and card["official"] is False, "judge type")
    summary["reviewStatus"] = card["status"]
    if card["status"] != "scored":
        return
    evidence = {"result.py": (root / "delivered.txt").read_text(encoding="utf-8")}
    for name in ("quality-scorecard.json", "evolve-metrics.json", "evolve-events.json"):
        evidence[name] = (score / name).read_text(encoding="utf-8")
    require(digest(json.dumps(evidence, ensure_ascii=False).encode()) == card["evidence_sha256"],
            "judge input changed")
    require(0 <= card["total_score"] <= 100 and len(card["dimensions"]) == 4, "review")
    attempts = [json.loads(row) for row in (root / "judge-meter.jsonl").read_bytes().splitlines()]
    calls = [e for e in attempts if e["event"] == "start"]
    require(1 <= len(calls) <= 4 and calls[-1]["model"] == card["model"]
            and attempts[-1]["event"] == "end" and attempts[-1]["num"] == calls[-1]["num"]
            and attempts[-1]["usage"]["total_tokens"] == card["usage"]["total_tokens"], "review calls")
    summary.update(reviewScore=card["total_score"], reviewCalls=len(calls))


def check_candidates(job, events, expanded, final):
    """Match every scored program to its immutable engine receipt, including non-winners."""
    seed, = [e for e in events if e["type"] == "seeded"]
    nodes = {node["index"]: node for node in job["nodes"]}
    require(len(nodes) == len(job["nodes"]) and seed["nodeIndex"] == 0 and
            seed["codeHash"].removeprefix("sha256:") == final["baselineSha"] == nodes[0]["sha"]
            and digest(nodes[0]["text"].encode()) == final["baselineSha"], "baseline receipt")
    evaluations = [e for e in events if e["type"] == "evaluated"]
    scores = {e["nodeIndex"]: e for e in evaluations}
    require(len(scores) == len(evaluations) and
            len({e["nodeIndex"] for e in expanded}) == len(expanded), "duplicate node")
    if job["stop"] == "rounds":
        require(len(expanded) == job["attempts"] == 16, "incomplete search")
    valid = {e["nodeIndex"] for e in expanded if e["valid"]}
    require(set(nodes) == valid | {0} and set(scores) == valid, "scored nodes")
    for e in expanded:
        i = e["nodeIndex"]
        if not e["valid"]:
            require(e.get("score") is None, "invalid candidate scored")
            continue
        node = nodes[i]
        require(node["provider"] == "model" and node["parent"] == e["parentIndex"] in nodes and
                node["parent"] < i, "candidate lineage")
        require(node["sha"] == e["codeHash"].removeprefix("sha256:") == digest(node["text"].encode()),
                "candidate content")
        require(node["gate"] == scores[i]["gateScore"] and node["rollout"] == scores[i]["rolloutScore"]
                and math.isfinite(node["gate"]) and node["score"] == e["score"], "candidate score")


def check_progress(root, job, final):
    """Compare sampled desktop progress with the final engine state, allowing missed updates."""
    samples = [json.loads(row) for row in (root / "observed.jsonl").read_bytes().splitlines()]
    require(samples and samples[-1]["status"] == "done" and
            all(s["status"] == "running" for s in samples[:-1]), "incomplete observation")
    nodes = {n["index"]: n for n in job["nodes"]}
    seen = set()
    for sample in samples:
        require(sample["id"] == final["id"] and sample["mode"] == final["kind"], "foreign progress")
        for record in sample["candidates"]:
            index = record["index"]
            require(index in nodes and all(record[k] == nodes[index][k]
                                           for k in ("parent", "sha", "score")), "progress drift")
            if index:
                require(record["gateValue"] == nodes[index]["gateValue"], "raw measurement drift")
                seen.add(index)
    require(seen, "no live candidate observed")
    return len(seen)


def check_prompts(root, requests, receipts, expected, final):
    facts = json.loads((root / "composer-check.json").read_bytes())
    require(all(facts[k] is True for k in ("visibleExact", "contentExact", "submitted", "historyExact"))
            and facts["length"] == len(expected) and facts["lineBreaks"] == expected.count("\n"),
            "composer check")
    for request, receipt in zip(requests, receipts):
        require(request["timestamp"] <= receipt["timestamp"], "turn finished before submission")
    catalog = json.loads((root / "catalog.json").read_bytes())
    require(catalog["version"] == final["probe"]["runtimeVersion"], "host version")
    design, = [s for s in catalog["skills"] if s["name"] == final["skill"]]
    require(design["packagedSha"] == final["skillSha"] and design.get("enabled") is True,
            "installed skill")
    methods = {t["name"]: t for t in catalog["servers"]["sdresearch"]}
    for method, key in (("evolve_run", "ticket"), ("evolve_probe", "ticket"), ("task_step", "job")):
        require(key in methods[method]["required"], "missing MCP method argument")


def verify_gate_replay(job, final, expanded, replay):
    """Verify a separate gate rerun without treating it as an original evaluation."""
    start = final["split"]["rolloutShards"]
    require(replay["job"] == job["id"] and replay["backend"] == "bwrap"
            and replay["evaluatorSha"] == final["evaluatorSha"]
            and replay["shards"] == list(range(start, start + final["split"]["gateShards"])),
            "gate inputs")
    rejected = {e["nodeIndex"]: e for e in expanded if not e["valid"] and e.get("codeHash")}
    sources = job.get("unscoredSources", [])
    require(len(sources) == len(rejected) and {n["index"] for n in sources} == set(rejected),
            "unscored inventory")
    for n in sources:
        event = rejected[n["index"]]
        require(n["sha"] == event["codeHash"].removeprefix("sha256:")
                and n["parent"] == event.get("parentIndex"), "unscored lineage")
    programs = {n["index"]: n for n in job["nodes"] + sources if n.get("text")}
    rows = replay["results"]
    require(len(rows) == len(programs) and {r["index"] for r in rows} == set(programs),
            "gate coverage")
    rescored = []
    for row in rows:
        index = row["index"]
        node = programs[index]
        require(row["sha"] == node["sha"] == digest(node["text"].encode()), "gate program")
        if "error" in row:
            require(index in rejected and row["error"] and "value" not in row, "gate replay failed")
            continue
        require(type(row["value"]) in (int, float) and math.isfinite(row["value"]), "gate value")
        if index in rejected:
            rescored.append(index)
        else:
            expected = node["gateValue"] if index else final["probe"]["value"]
            require(row["value"] == expected, "gate measurement changed")
    return dict(gateReplayed=len(rows), unscoredWithGateValue=sorted(rescored),
                unavailableSources=sum(not n.get("text") for n in sources))


def verify_byte_counts(job, final, evaluator, report):
    """Supplementary accounting for the orig / (orig + comp) evaluator only."""
    split = final["split"]
    first = split["rolloutShards"] + split["gateShards"]
    cases = list(range(first + split["testShards"]))
    random.Random(split["seed"]).shuffle(cases)
    require(report["cases"] == cases[first:], "held-out case permutation")
    measured = evaluator.replace('"metrics": {"compression_score": score}',
                                 '"metrics": {"compression_score": score}, "original": orig, "encoded": comp')
    require(measured != evaluator and report["backend"] == "bwrap"
            and report["evaluatorSha"] == final["evaluatorSha"]
            and report["instrumentedSha"] == digest(measured.encode())
            and report["slots"] == list(range(first, first + split["testShards"])), "byte count inputs")
    nodes = {n["index"]: n for n in job["nodes"]}
    baseline, winner = report["results"]
    for row, index, score in zip((baseline, winner), (0, job["winner"]), job["test"], strict=True):
        raw, size = row["original"], row["encoded"]
        require(row["index"] == index and row["source"] == nodes[index]["sha"]
                and type(raw) is int and type(size) is int and raw > 0 and size > 0
                and raw / (raw + size) == score == row["score"], "byte count mismatch")
    require(baseline["original"] == baseline["encoded"] == winner["original"], "changed input size")
    return dict(originalBytes=winner["original"], compressedBytes=winner["encoded"],
                fractionSaved=1 - winner["encoded"] / winner["original"])


def audit(root):
    def read(name):
        return json.loads((root / (name + ".json")).read_bytes())

    def sha(name):
        return digest((root / name).read_bytes())

    require(sha("inputs.json") == "afac021f16aa5d38341f31dc4900bb12305d8d5a1af2f90761a9f0ce482b98cd",
            "changed input at a9c6b3c4")
    inputs, trace, host = read("inputs"), read("trace"), read("host")
    users = [e for e in trace if e.get("role") == "user"]
    require(len(users) == 4 and [e["content"] for e in users[1:]] == [inputs["confirmation"]] * 3,
            "unexpected intervention")
    actual = users[0]["content"]
    exact = actual == inputs["q"]
    # This is an evidence checker, never a waiver of the source-input assertion.
    require(exact or actual == inputs["q"].replace("\n", ""), "changed question beyond missing LF")
    require(read("step1")["objective"].startswith(actual.removeprefix("/evolve-design --algorithm puct ")),
            "design goal does not match persisted prompt")
    ids = [e["request_id"] for e in users]
    ends = [e for e in trace if e.get("event_type") == "chat.request_completed"]
    require(len(set(ids)) == 4 and ids == [e["request_id"] for e in ends] and
            all(e["status"] == "success" for e in ends), "chat receipts")
    require(read("setup")["sessions"] == [host["session_id"]] and
            sorted(ids) == sorted(e["request_id"] for e in host["executions"]
                                  if e["state"] == "succeeded" and e["session_id"] == host["session_id"]),
            "persistent receipts")
    require(all(a["timestamp"] <= b["timestamp"] for a, b in zip(ends, users[1:]))
            and 0 < ends[-1]["timestamp"] - users[0]["timestamp"] <= 7200, "timing")
    draft, final = read("draft"), read("final")
    for number, state in enumerate([read("step1"), read("step2"), read("step3"), final], 1):
        require(state["step"] == number and state["id"] == final["id"] and
                state["status"] == ("done" if number == 4 else "design"), "checkpoint identity")
        require(state["kind"] == "program" and state["algorithm"] == "puct" and not state["local"],
                "wrong mode")
        require(state["skill"] == "evolve-design" and
                state["skillSha"] == sha("design-skill.txt"), "design skill")
        for key in ("baseline", "evaluator"):
            require(state[key + "Sha"] == digest(draft[key].encode()), "changed " + key)
        if number > 1:
            require(state["workers"] == 4 and state["rounds"] == 16 and
                    state["split"] == dict(rolloutShards=6, gateShards=12, testShards=6, seed=0, shardRows=1),
                    "tutorial budget")
            require(state["probe"] == final["probe"] and state["probe"]["backend"] == "bwrap",
                    "isolation")
        if number > 2:
            require(state["generation"]["thinking"] == "enabled" and
                    state["generation"]["thinkingEffort"] == "low", "thinking")
    if exact:
        check_prompts(root, users, ends, inputs["q"], final)
    job = read("job")
    require(job["method"] == "puct" and job["provider"] == "model" and
            job["service"] == "sdresearch.evolve_run" and job["runtimeChannel"] == "host" and
            job["runtimeVersion"] == final["probe"]["runtimeVersion"] in {"0.9.233", "0.9.234", "0.9.235"}, "MCP")
    require(job["model"] == final["model"] and job["budget"]["maxTokensPerCall"] == 96000 and
            job["budget"]["maxTokens"] == 600000 and job["peakRequestBatch"] == 4, "budget")
    raw = (root / "meter.jsonl").read_bytes()
    if (root / "search-meter.jsonl").exists():
        search = (root / "search-meter.jsonl").read_bytes()
        require(raw == search + (root / "judge-meter.jsonl").read_bytes(), "request partition")
        raw = search
    traffic = [json.loads(line) for line in raw.splitlines()]
    starts = [e for e in traffic if e["event"] == "start"]
    finished = [e for e in traffic if e["event"] == "end"]
    require(not any(e["event"] == "interrupted" for e in traffic) and
            len(starts) == len(finished) == len(set(e["num"] for e in starts)) == job["calls"] + 1
            and {e["num"] for e in starts} == {e["num"] for e in finished}, "call accounting")
    require(starts[0]["containsDesignSkill"] and not starts[0]["stream"] and
            all(e["model"] == job["model"] and e["effort"] == "low" and e["stream"] for e in starts[1:])
            and all(e["finishReasons"] == ["stop"] for e in finished), "model requests")
    tokens = sum(e["usage"]["total_tokens"] for e in finished if e["num"] != starts[0]["num"])
    require(tokens == job["modelTokens"] and 0 < tokens <= job["budget"]["maxTokens"], "usage")
    events = [e["event"] for e in job["engineEvents"]]
    require(job["engineEvents"] == read("score/evolve-events"), "event archive")
    last, = [e for e in events if e["type"] == "search_finished"]
    winner = job["winner"]
    expanded = [e for e in events if e["type"] == "expanded"]
    require(last["bestNodeIndex"] == winner and last["expansionsPlanned"] == 16 and
            job["calls"] == job["attempts"] <= 16 and len(expanded) <= 16, "expansions")
    check_candidates(job, events, expanded, final)
    score, delivery = read("score/quality-scorecard"), read("score/delivery")
    require(score["run_id"] == job["id"] and score["search_status"] == job["searchStatus"] and
            score["scorecard"] == job["scorecard"] and score["score"] == last.get("bestTestScore"),
            "upstream scorecard")
    require(job["searchStatus"] in ("succeeded", "budget_exhausted") and
            (last["status"] == job["searchStatus"] or
             (job["searchStatus"] == "budget_exhausted" and last["status"] == "stopped")), "search status")
    summary = dict(design=final["id"], job=job["id"], status=job["searchStatus"], calls=job["calls"],
                   searchTokens=tokens, expansions=len(expanded), valid=sum(bool(e["valid"]) for e in expanded),
                   oversized=job.get("oversizedReplies", 0), upstreamScore=score["score"],
                   delivery=delivery, tools=[row["call"]["name"] for row in trace if "call" in row],
                   inputExact=exact, lostNewlines=inputs["q"].count("\n") - actual.count("\n"),
                   uniqueFileHashes=len({e["codeHash"] for e in expanded if e.get("valid")}), strictCI=False)
    if exact:
        summary["liveCandidatesObserved"] = check_progress(root, job, final)
    if job["searchStatus"] == "budget_exhausted":
        quota = job["blockedReservation"]
        require(job["stop"] == "budget_exhausted" and delivery == {"skipped": True, "reason": job["stop"]}
                and quota["remaining"] == job["budget"]["maxTokens"] - tokens
                and quota["perCall"] == job["budget"]["maxTokensPerCall"]
                and 0 < quota["slots"] <= final["workers"]
                and quota["required"] == quota["slots"] * quota["perCall"] > quota["remaining"],
                "budget stop")
        summary["reservation"] = quota
    if job["runtimeVersion"] == "0.9.235":
        summary.update(verify_gate_replay(job, final, expanded, read("gate-replay")))
    if (root / "holdout-bytes.json").exists():
        summary.update(verify_byte_counts(job, final, draft["evaluator"], read("holdout-bytes")))
    if job["runtimeVersion"] in {"0.9.234", "0.9.235"}:
        publication = read("publication")
        require(exact and publication["design"] == final["id"] and publication["job"] == job["id"]
                and publication["recorded"] is True, "missing run history")
        summary["savedVersions"] = publication["saved"]
        if delivery["skipped"]:
            reason = "budget_exhausted" if job["searchStatus"] == "budget_exhausted" else "seed_won"
            require(delivery["reason"] == job["deliverySkipped"] == reason
                    and publication["saved"] == [] and publication["version"] is None
                    and "未发布" in publication["result"], "publication after skip")
            replay = read("skipped-recheck")
            selected, = [n for n in job["nodes"] if n["index"] == winner]
            require(replay["id"] == job["id"] and replay["winner"] == winner
                    and replay["candidateSha"] == selected["sha"]
                    and replay["baselineSha"] == final["baselineSha"]
                    and replay["evaluatorSha"] == final["evaluatorSha"]
                    and replay["scores"] == job["test"] and replay["backend"] == "bwrap"
                    and len(replay["shards"]) == final["split"]["testShards"], "skipped winner recheck")
            summary.update(winner=winner, measurements=job["test"])
            if (root / "board-observed.json").is_file():
                board = read("board-observed")
                require(board["design"] == final["id"] and board["job"] == job["id"], "foreign board")
                summary["desktop"] = {k: board[k] for k in ("control", "panel", "traceButton", "replayButton")}
            if (root / "skipped-independent.json").is_file():
                extra = read("skipped-independent")
                require(extra["backend"] == "bwrap" and extra["source_sha256"] == selected["sha"]
                        and extra["samples"] == 28 and extra["exact"] and extra["freshProcess"]
                        and extra["shuffled"], "skipped extra check")
                summary["additionalChecks"] = extra["samples"]
            if (root / "skipped-edge.json").is_file():
                edge = read("skipped-edge")
                require(edge["backend"] == "bwrap" and edge["source_sha256"] == selected["sha"],
                        "skipped edge source")
                summary["edgeChecks"] = edge["cases"]
        else:
            require(not job.get("deliverySkipped") and publication["version"] == job["version"]
                    and publication["saved"] == [job["version"]], "wrong published version")
    if delivery["skipped"]:
        require(job["searchStatus"] == "budget_exhausted" or winner in (0, None), "missing artifact")
        if not (root / "delivered.txt").exists():
            require(not job.get("version") and not (root / "version.json").exists(), "missing saved version")
            return summary
        # Keep checking the unexpected plugin output, but reject the archive at the CLI.
        summary["unexpectedPublication"] = True
    else:
        require(job["searchStatus"] == "succeeded" and winner > 0, "invalid publication")
    node, = [n for n in job["nodes"] if n["index"] == winner]
    selected, = [e for e in expanded if e["nodeIndex"] == winner]
    version, meta, replay = read("version"), read("result/metadata"), read("recheck")
    require(job["version"] == version["id"] == meta["version"] == replay["version"] and
            job["id"] == version["judgment"]["id"] == meta["runId"] == replay["runId"], "provenance")
    require(any(t.get("name") == "mcp_sdresearch_evolve_run" and t["id"] == job["id"]
                for t in version["tools"]), "missing MCP source")
    require(meta["engineEvents"] == job["engineEvents"] and meta["sha256"] == replay["sha256"]
            and meta["split"] == final["split"] and meta["shards"] == replay["shards"]
            and len(meta["shards"]) == 6 and replay["backend"] == "bwrap", "replay inputs")
    for name, expected in meta["sha256"].items():
        require(name in {"baseline.py", "candidate.py", "evaluate.py", "replay.json"} and
                sha("result/" + name + ".txt") == expected, "changed source")
    require(meta["sha256"]["baseline.py"] == final["baselineSha"] and
            meta["sha256"]["evaluate.py"] == final["evaluatorSha"], "changed evaluation")
    require(job["test"] == meta["test"] == replay["scores"] and len(job["test"]) == 2
            and all(math.isfinite(x) for x in replay["scores"]), "held-out test")
    require(selected["valid"] and selected["codeHash"].removeprefix("sha256:") == sha("delivered.txt")
            == digest(node["text"].encode()) == node["sha"] == version["sha"]
            == meta["sha256"]["candidate.py"], "winner content")
    if not delivery["skipped"]:
        require(version["sha"] == delivery["sha256"], "delivery hash")
    receipt = (root / "provenance.txt").read_text(encoding="utf-8")
    require(all(item in receipt for item in ("evolve-" + final["id"], version["sha"], job["id"],
                                             "mcp_sdresearch_evolve_run", job["scorecard"])),
            "desktop receipt")
    module = ast.parse((root / "delivered.txt").read_bytes())
    require({"compress", "decompress"} <= {n.name for n in module.body if isinstance(n, ast.FunctionDef)},
            "codec functions")
    for stmt in ast.walk(module):
        names = ([alias.name for alias in stmt.names] if isinstance(stmt, ast.Import)
                 else [stmt.module or ""] if isinstance(stmt, ast.ImportFrom) else [])
        require(not any(name.split(".")[0] in {"bz2", "lzma", "zlib"} for name in names), "import")
    summary.update(winner=winner, version=job["version"], measurements=job["test"])
    if (root / "independent.json").exists():
        extra = read("independent")
        require(extra["exact"] and extra["samples"] == 28 and extra["shuffled"] and extra["freshProcess"]
                and extra["backend"] == "bwrap" and extra["source_sha256"] == version["sha"], "extra test")
        summary.update(additionalChecks=extra["samples"])
    if (root / "edge.json").exists():
        edge = read("edge")
        require(edge["backend"] == "bwrap" and edge["source_sha256"] == version["sha"], "edge targets")
        summary["edgeChecks"] = edge["cases"]
    if (root / "search-meter.jsonl").exists():
        review(root, summary)
    return summary


if __name__ == "__main__":
    report = audit(Path(sys.argv[1]))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if "--require-exact-input" in sys.argv and not report["inputExact"]:
        raise SystemExit("The persisted first user message lost line breaks")
    if report.get("unexpectedPublication"):
        raise SystemExit("Plugin published despite upstream skip")
