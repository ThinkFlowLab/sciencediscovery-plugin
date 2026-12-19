"""Verify captured WorkSwarm DRB-59 data. Does not score report quality."""
from ast import literal_eval
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from sd_verify_host_usage import one, require


def read(folder, stem):
    return json.loads((folder / (stem + ".json")).read_bytes())


def audit_turn(folder):
    sub, ui, host, trace = (read(folder, n) for n in ("submitted", "ui", "host", "trace"))
    sid = read(folder, "setup")["sessions"][0]
    user = one([m for m in trace if m.get("role") == "user"], "user turn")
    require(sub["session"] == ui["session"] == host["session_id"] == sid
            and user["content"] == sub["prompt"] == (folder/"prompt.txt").read_text(encoding="utf-8"),
            "session or input mismatch")
    run = one(host["executions"], "chat execution")
    require(run["request_id"] == user["request_id"] and run["state"] == "succeeded"
            and run["session_id"] == sid and not run["cancellation_requested"], "incomplete run")
    ends = [m for m in trace if m.get("event_type") == "chat.request_completed"]
    seconds = ends[-1]["timestamp"] - sub["at"]
    require(host["status"] == "done" and all(e["status"] == "success" for e in ends)
            and 0 < seconds <= 7200 and ui["time"] >= ends[-1]["timestamp"], "timing or status")
    events = list(map(json.loads, (folder / "meter.jsonl").read_bytes().splitlines()))
    streams = [e for e in events if e["event"] == "start" and e["stream"] and e["tools"]]
    main = [e for e in streams if "subagent_wait" in e["tools"]]
    children = [e for e in streams if e not in main]
    require(main and all(s["model"] == "deepseek-flash" for s in streams), "wrong model")
    stats = host["session_usage"]
    for key, group in (("main", main), ("others", children)):
        usage = stats[key]
        finished = [one([e for e in events if e["event"] == "end" and e["num"] == s["num"]],
                        "meter end") for s in group]
        require(usage["calls_total"] == len(group) and all(e["finishReasons"] for e in finished)
                and sum(e["usage"]["prompt_tokens"] for e in finished) == usage["input_tokens"]
                and sum(e["usage"]["completion_tokens"] for e in finished) == usage["output_tokens"],
                "usage mismatch " + key)
    persisted = host["history"]
    require(sum(m["usage"]["total_tokens"] for m in persisted if m.get("event_type") == "chat.usage_summary")
            == stats["main"]["input_tokens"] + stats["main"]["output_tokens"], "persisted usage")
    calls = [m["call"] for m in trace if m.get("event_type") == "chat.tool_call"]
    results = {m["tool_call_id"]: m for m in trace if m.get("event_type") == "chat.tool_result"}
    require(len(results) == len(calls) and set(results) == {m["tool_call_id"] for m in persisted
            if m.get("event_type") == "chat.tool_result"} and all(
                results[c["tool_call_id"]]["tool_name"] == c["name"] for c in calls), "tool linkage")
    return dict(seconds=round(seconds, 3), main=stats["main"], others=stats["others"],
                tools=Counter(c["name"] for c in calls), extraRequests=sum(
                    1 for e in events if e["event"] == "start" and not e["stream"])), calls, results, children


def probe(folder):
    summary, calls, results, children = audit_turn(folder)
    call, receipt = read(folder, "child")
    doi = "10.1038/s41586-018-0176-1"
    require([c["name"] for c in calls] == ["subagent_spawn", "subagent_wait"]
            and children and all("search_literature" in s["tools"] for s in children)
            and call["name"] == receipt["tool_name"] == "search_literature"
            and call["tool_call_id"] == receipt["tool_call_id"]
            and json.loads(call["arguments"])["query"] == doi and any(
                item["id"] == call["tool_call_id"] and item.get("name") == "search_literature"
                for s in children for item in s["protocol"]), "child tool discovery or execution")
    result = literal_eval(receipt["result"])
    row = one(result["rows"], "DOI record")
    answer = read(folder, "ui")["answer"]
    require(row["doi"] == doi and row["source"] == "crossref" and not result["saved"]
            and doi in answer and row["title"] in answer and doi in results[calls[-1]["tool_call_id"]]["result"],
            "DOI delivery mismatch")
    return dict(summary, title=row["title"], doi=doi, countedAsE2E=False)


def coverage(body, queries):
    """Identifier overlap only, no claims about what a paper supports."""
    import re
    from urllib.parse import unquote

    def extract(value):
        return {m.rstrip(".,;:，。；") for m in re.findall(
            r"\b10\.\d{4,9}/[-._;:/a-z0-9]+", unquote(value).casefold())}

    available = set()
    for query in queries:
        for row in query["rows"]:
            for key in ("doi", "identifier", "url"):
                available.update(extract(row.get(key) or ""))
    cited = extract(body)
    return dict(reportDOIs=len(cited), indexedDOIs=len(available),
                matched=sorted(available & cited), outsideSearchRecords=sorted(cited - available))


def research(folder):
    summary, calls, results, children = audit_turn(folder)
    submission, audit, ui, reopened = (read(folder, n) for n in ("submitted", "audit", "ui", "reopened"))
    spec = (folder.parent / "upstream/deepresearchbench.real.spec.ts").read_bytes()
    require(sha256(spec).hexdigest() == submission["specHash"] ==
            "da93ef79ede7559df7337791eecb5678964bbf9c3bef5e199fa2cc7a11e4bb89"
            and sha256(submission["prompt"].encode()).hexdigest() ==
            "3fde45195aa912f5d558398a27054ac5491470d9f7bc25baf90b7b5506fc981f", "source or prompt")
    require(audit["session"] == ui["session"] == reopened["session"] and ui["time"] < reopened["time"],
            "session or reload mismatch")
    queries = []
    for call in calls:
        if call["name"] != "search_literature":
            continue
        args = json.loads(call["arguments"])
        result = results[call["tool_call_id"]]
        data = result["retrieval"]
        require("五次文献" not in result["result"], "fixed cutoff recurred")
        if "error" not in data:
            require(data["query"] == args["query"] and data["source"] == args.get("source", "all")
                    and len(data["rows"]) <= args.get("limit", 5), "wrong search result")
        queries.append(data)
    require(len(queries) >= 7 and queries[5]["rows"] and queries[6]["rows"], "no search beyond old cutoff")
    records = [row for q in queries for row in q["rows"]]
    summary.update(searches=len(queries), searchErrors=sum("error" in q for q in queries),
                   rows=len(records), scopes=Counter(r.get("scope", "unknown") for r in records),
                   approvals=len(audit["approvals"]), children=len(audit["children"]),
                   race="not_run", fact="not_run", strictPass=False)

    return summary, results, queries


def links(body, results, queries):
    import re
    hits = [r for q in queries for r in q["rows"]]
    urls = set(re.findall(r'https?://[^)\s>]+', body))
    records = {r["url"] for r in hits}
    pages = {m["result"].splitlines()[0].removeprefix("URL: ") for m in results.values()
             if m["tool_name"] == "fetch_webpage" and "Status: 200" in m["result"]}
    aliases = {"https://doi.org/" + r["doi"] for r in hits if r.get("doi")}
    for link in records:
        pmc = re.fullmatch(r"https://europepmc.org/article/PMC/(PMC\d+)", link)
        if pmc:
            aliases.add("https://pmc.ncbi.nlm.nih.gov/articles/" + pmc[1] + "/")
    unmatched = urls - records - pages - aliases
    return dict(unique=len(urls), direct=len(urls & records), pages=len((urls - records) & pages),
                aliases=sorted((urls - records - pages) & aliases), unmatched=sorted(unmatched))


def delivery(folder):
    summary, results, queries = research(folder)
    name = "deepresearchbench-59.md"
    raw = (folder/name).read_bytes()
    body = raw.decode()
    ui, replay, reader, source = (read(folder, k) for k in ("ui", "reopened", "reader", "source"))
    audit = read(folder, "audit")
    version = one(audit["declared"], "declared version")
    publication = one([r for r in results.values() if r["tool_name"] == "declare_artifact"], "receipt")
    receipt = json.loads(publication["result"])
    digest = sha256(raw).hexdigest()
    require(digest == version["sha"] == receipt["sha256"] and version["text"] == body and not version["cut"]
            and version["file"] == receipt["path"] == name and version["origin"] == "llm_declared"
            and version["request_id"] == publication["request_id"] and name in audit["files"]
            and receipt["version_id"] == f'version-{version["id"]}', "report or hash mismatch")
    label = f'{name} · v{version["id"]}'
    require(ui["labels"] == replay["labels"] == {label: 1} and name in ui["answer"] == replay["answer"]
            and ui["session"] == reader["session"] == source["session"] and reader["label"] == label
            and body.splitlines()[0].lstrip("# ") in reader["visible"] and body.strip() in source["body"]
            and replay["time"] < reader["time"] < source["time"], "report not readable after reload")
    require(summary["tools"]["send_file_to_user"] == 1 and not audit["approvals"] and not audit["children"]
            and not summary["tools"]["subagent_spawn"] and not summary["tools"]["task_tool"], "trajectory")
    return dict(summary, sha256=digest, reportBytes=len(raw), doi=coverage(body, queries),
                urls=links(body, results, queries), version=receipt["version_id"], reopened=True)


if __name__ == "__main__":
    base = Path(sys.argv[1])
    print(json.dumps(dict(diagnostic243=probe(base/"drbProbe"), drb59=delivery(base/"drb59")), indent=2))
