"""Correlate desktop receipts, blind probe attempts and native engine events."""
import hashlib
import json
import math
import sys
from pathlib import Path

from sd_verify_rubric import check, inspect


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def verify(folder):
    data = inspect(folder)
    inputs = json.loads((folder / 'inputs.json').read_bytes())
    attempts = [json.loads((folder / f'snapshot{i+1}.json').read_bytes())
                for i in range(len(data['turns']))]
    first, last = attempts[0], attempts[-1]
    check(first["rubric"] == inputs["rubric"], "rubric changed")
    for index, state in enumerate(attempts):
        for key in ('id', 'objective', 'rubric', 'model', 'algorithm', 'rounds', 'scaleMax'):
            check(state[key] == first[key], f"changed {key}")
        prior = state.get("priorProbes", [])
        check(len(prior) == index, "missing or repeated prior attempt")
        for prev, row in zip(attempts, prior):
            check(prev["status"] == "failed" and not prev.get("job")
                  and row["seed"] == prev["seed"] and row["error"] == prev["error"]
                  and row["calls"] == prev["judgeRequests"] == 8, "invalid prior probe")
    observed = sum(r["calls"] for r in last.get("priorProbes", [])) + last.get("judgeRequests", 0)
    check(observed <= 40, "exceeded blind evaluation budget")
    check(data["rubricWithoutTools"] >= 8 * len(attempts), "missing blind probe requests")
    trace = json.loads((folder / 'trace.json').read_bytes())
    creates = [e for e in trace if e.get('tool_name') == 'create_evolve_run']
    check(len(creates) == len(attempts), "missing or duplicate creation")
    for row in creates:
        check(f'"runId": "{first["id"]}"' in row["result"], "design receipt changed")
    check(all(c["mode"] == "llm_judge" and c["frozen"] for c in data["calls"]
              if c["name"] == "create_evolve_run"), "wrong tool mode or rubric")
    data.update(experimentRequests=observed, searchCompleted=False)
    job = last.get("job")
    if not job:
        check(last["status"] != "done", "missing job")
        return data
    card = job['gradingCard']
    measure = card['criteria'][0]['measure']
    check(measure["kind"] == "llm_judge" and measure["judgeModelId"]
          and measure["scale"] == {"min": 0, "max": 10}
          and measure["rubricCas"] == "sha256:" + sha(inputs["rubric"]), "incorrect scoring")
    body = {k: v for k, v in card.items() if k != "hash"}
    check(card['hash'] == job["scorecard"] == "sha256:" + sha(json.dumps(body, sort_keys=True)),
          "scorecard digest mismatch")
    check(job['calls'] == sum(job['callRoles'].values()) == last['judgeRequests'], "call count mismatch")
    events = job["engineEvents"]
    final = events[-1]
    check(last["status"] == "done" and final["type"] == "search_finished"
          and final["status"] in ("succeeded", "budget_exhausted"), "unexpected terminal state")
    nodes = {n["index"]: n for n in job["nodes"]}
    for n in nodes.values():
        check(n["sha"] == sha(n["text"]), "candidate digest mismatch")
    check(job["winner"] == final["bestNodeIndex"] and job["winner"] in nodes, "incorrect winner")
    valid = {e["nodeIndex"] for e in events if e["type"] == "expanded" and e["valid"] is True}
    scores = {}
    for e in events:
        if e["type"] == "evaluated":
            score = next((e[k] for k in ("gateScore", "rolloutScore", "reward")
                          if e.get(k) is not None), None)
            if type(score) in (float, int) and math.isfinite(score):
                scores[e["nodeIndex"]] = score
    check(bool(valid & scores.keys() & nodes.keys()), "no graded expansion")
    receipt = json.loads((folder / "receipt.json").read_bytes())
    winner = nodes[job["winner"]]
    check(receipt["id"] == job["version"] and receipt["judgment"]["id"] == job["id"]
          and receipt["judgment"]["engineEvents"] == events
          and receipt["sha"] == winner["sha"] == sha(receipt["text"]), "artifact mismatch")
    for event in events:
        if event["type"] == "expanded" and event.get("valid"):
            node = nodes[event["nodeIndex"]]
            check(event["codeHash"] == "sha256:" + node["sha"]
                  and event["score"] == node["score"] == scores[node["index"]],
                  "inconsistent candidate scores")
    board = (folder / "board.txt").read_text(encoding="utf-8")
    check(all(str(n["score"]) in board for n in nodes.values()), "dashboard scores missing")
    data.update(version=receipt["id"], artifactSha=receipt["sha"])
    data.update(searchCompleted=True, valid=sorted(valid), scores=scores, winner=job["winner"],
                terminal=final["status"], callRoles=job["callRoles"])
    return data


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), indent=2, ensure_ascii=False))
