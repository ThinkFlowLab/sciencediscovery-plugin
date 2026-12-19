"""Recheck the captured memory-declare journey, including both approval interrupts."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from sd_verify_host_usage import one, require


def verify(root, *, require_card=False):
    folder = root / "citation"

    def read(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    def sha(text):
        return hashlib.sha256(text.encode()).hexdigest()

    spec = (root / "upstream/memory-declare.real.spec.ts").read_text(encoding="utf-8")
    form, host, trace, ui = [read(n) for n in ("submitted", "host", "trace", "ui")]
    sid = read("setup")["sessions"][0]
    require(sid == form["session"] == ui["session"] == host["session_id"]
            and host["status"] == "done" and not host["has_more"]
            and sha(spec) == form["specHash"], "unmatched session or spec")

    def literals(name):
        lines = re.search(r"const " + name + r" = \[\n(.*?)\n\]\.join", spec, re.S)[1]
        return "\n".join(line.strip()[1:-2] for line in lines.splitlines())

    raw = (folder / "memory-source.csv").read_bytes()
    prompt = literals("PROMPT")
    for key in ("SOURCE_NAME", "REPORT_NAME"):
        prompt = prompt.replace("${" + key + "}", re.search('const ' + key + ' = "([^"]+)"', spec)[1])
    question = one([m for m in trace if m["role"] == "user"], "user")
    require(raw == literals("SOURCE_CSV").encode() and prompt == form["prompt"]
            and question["content"] == prompt + "\n【上传文档】\n\n@$FIXTURES/citation/memory-source.csv",
            "changed source or prompt")
    final = one([m for m in trace if m.get("event_type") == "chat.final"], "assistant final")
    done = one([m for m in trace if m.get("event_type") == "chat.request_completed"
                and m["request_id"] == final["request_id"]], "final terminal")
    seconds = done["timestamp"] - form["at"]
    require(0 < seconds <= 1200 and form["at"] <= final["timestamp"] / 1000 <= done["timestamp"]
            and done["status"] == "success" and "[sourcefile1]" in final["content"]
            and "[sourcefile1]" in ui["answer"], "missing final answer or timeout")
    execution = one(host["executions"], "host run")
    require(execution["state"] == "succeeded" and execution["request_id"] == question["request_id"],
            "incomplete execution")
    approvals = read("approvals")
    require(len(approvals) in (1, 2) and approvals[0]["payload"]["file_path"] ==
            "$FIXTURES/citation/memory-source.csv", "unexpected approval context")
    for idx, name in enumerate(["grant", "list-grant"][:len(approvals)]):
        grant = read(name)
        require(approvals[idx]["time"] <= grant["at"] <= final["timestamp"] / 1000
                and grant["permission"] == ("session_allow" if idx == 0 else "allow_once"),
                "approval mismatch")

    calls = [m["call"] for m in trace if m.get("event_type") == "chat.tool_call"]
    names = [c["name"] for c in calls]
    require(names.index("query_graph") < names.index("declare_claim") < len(names)-1
            and names[-1] == "declare_artifact" and "declare_evidence" not in names, "incorrect order")

    def tool(name):
        call = one([c for c in calls if c["name"] == name], name)
        result = one([m for m in trace if m.get("tool_name") == name
                      and m["tool_call_id"] == call["tool_call_id"]], name + " receipt")
        return json.loads(call["arguments"]), json.loads(result["result"])

    args, hits = tool("query_graph")
    claim, pending = tool("declare_claim")
    declaration, receipt = tool("declare_artifact")
    source, report = read("versions")
    hit = one(hits["hits"], "registered source")
    require(args["query"] == hit["extra"]["filename"] == "memory-source.csv"
            and hit["label"] == "SourceFile" and source["upload_id"] == hit["extra"]["file_id"]
            == claim["cites_source_file_aliases"]["sourcefile1"] == hit["id"]
            and pending["status"] == "pending_artifact"
            and report["file_claims"] == [dict(text=claim["content"], aliases=["sourcefile1"])],
            "claim does not cite queried upload")
    body = (folder / "smoke-verified/memory_report.md").read_text(encoding="utf-8")
    writer = one([c for c in calls if c["name"] == "write_file"], "write")
    require(declaration["path"] == receipt["path"] == report["file"] == "memory_report.md"
            and receipt["version_id"] == "version-" + str(report["id"])
            and report["origin"] == "llm_declared" and report["sha"] == sha(body) == receipt["sha256"]
            and body == report["text"] == json.loads(writer["arguments"])["content"],
            "unverified report")
    ref = one(read("links")["references"], "reference")
    require(ref["sha"] == source["sha"] == sha(source["text"]) and ref["version"] == source["id"]
            and ref["text"] == raw.decode().rstrip("\n") == source["text"]
            and set(re.findall(r"\[((?:sourcefile|evidence|artifact|dbrecord)\d+)\]", body))
            == {ref["label"]} == {"sourcefile1"}, "unresolved citation")
    for key in ("reader", "restored"):
        frame = read(key)
        require(frame["session"] == sid and frame["chips"] == body.count("[sourcefile1]") > 0
                and "memory-source.csv" in frame["opened"] and source["text"] in frame["opened"],
                "missing UI citation or preview")
        if require_card:
            require(frame["visible"] and frame["cardCount"] == 1
                    and frame["label"] == "memory_report.md · v2"
                    and frame["box"]["y"] >= frame["answerBox"]["y"] + frame["answerBox"]["height"],
                    "missing, duplicated or misplaced reply card")
    if require_card:
        published = one([r for r in trace if r.get("tool_name") == "declare_artifact"], "publication")
        require(report["request_id"] == question["request_id"] != final["request_id"]
                and report["reply_request"] == final["request_id"] == published["request_id"],
                "version detached from resumed reply")
    graph = read("network")
    require(["v2", "v1", "引用文件"] in graph["edges"] and ["v1", "fileclaim2-0", "引用文件"] in graph["edges"]
            and ["fileclaim2-0", "v2", "出自"] in graph["edges"] and "→ 引用文件" in read("graph")["text"]
            and source["sha"] in read("provenance")["trace"], "missing graph or source trace")
    events = [json.loads(line) for line in (folder/"meter.jsonl").read_bytes().splitlines()]
    streams = [e for e in events if e["event"] == "start" and e["stream"]]
    require(all(e["model"] == "deepseek-flash" for e in streams)
            and {"query_graph", "declare_claim", "declare_artifact"} <= set(streams[0]["tools"]),
            "missing model tool registration")
    ends = [one([e for e in events if e["event"] == "end" and e["num"] == s["num"]], "model end")
            for s in streams]
    stats = host["session_usage"]["main"]
    require(len(ends) == stats["calls_total"] > 0
            and sum(e["usage"]["prompt_tokens"] for e in ends) == stats["input_tokens"]
            and sum(e["usage"]["completion_tokens"] for e in ends) == stats["output_tokens"], "usage")
    return dict(seconds=round(seconds, 3), calls=names, usage=stats, chips=read("restored")["chips"],
                graphNodes=len(graph["nodes"]), graphEdges=len(graph["edges"]),
                cardCount=read("restored")["cardCount"], strictPass=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", nargs="?", type=Path, default=Path("."))
    parser.add_argument("--require-card", action="store_true",
                        help="Check approval recovery on the 0.9.239 captures")
    args = parser.parse_args()
    print(json.dumps(verify(args.folder, require_card=args.require_card), indent=2))
