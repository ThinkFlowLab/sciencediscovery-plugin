"""Audit the 0.9.237 L4 desktop captures without executing any captured programs."""
import csv
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

from sd_verify_host_usage import check, one, require


def read(folder, name):
    return json.loads((folder / (name + ".json")).read_bytes())


def inputs(folder):
    inline = folder.name == "inline"
    stem = "issue-67-34-inline-cards" if inline else "journey-real-request"
    raw = (folder.parent / "upstream" / (stem + ".real.spec.ts")).read_bytes()
    source = raw.decode()
    digest = hashlib.sha256(raw).hexdigest()
    if inline:
        template = re.search(r'const prompt = `([^`]+)`', source)[1]
        pairs = re.findall(r'\{ name: "([^"]+)", marker: "([^"]+)" \}', source)
        expected = [template.replace("${name}", n).replace("${marker}", m) for n, m in pairs]
        expected.append(re.search(r'const artifactFollowUp = "([^"]+)"', source)[1])
    else:
        expected = [re.search(r'"(Generate a small set of measurement data, [^"]+)"', source)[1]]
    rows = read(folder, "trace")
    sid = read(folder, "setup")["sessions"][0]
    users = [m for m in rows if m["role"] == "user"]
    require([m["content"] for m in users] == expected, "wrong prompt sequence")
    for idx, prompt in enumerate(expected, 1):
        form = read(folder, "submitted" + (str(idx) if idx > 1 else ""))
        require(form["prompt"] == prompt and form["session"] == sid and form["specHash"] == digest,
                "mismatched spec or submission")
    starts = [m for m in map(json.loads, (folder / "meter.jsonl").read_bytes().splitlines())
              if m["event"] == "start"]
    require(starts and all(m["model"] == "deepseek-flash" for m in starts), "unexpected model")
    return rows, [m["request_id"] for m in users]


def validate_version(folder, rows, version, rid, name, tool):
    raw = (folder / "smoke-verified" / name).read_bytes()
    require(version["origin"] == "llm_declared" and version["file"] == name
            and version["request_id"] == rid and version["source_mime"] == "text/markdown"
            and version["text"].encode() == raw and version["sha"] == hashlib.sha256(raw).hexdigest(),
            "invalid version or content")
    turn = [m for m in rows if m.get("request_id") == rid]
    calls = [m["call"] for m in turn if m.get("event_type") == "chat.tool_call"]
    decl = one([c for c in calls if c["name"] == "declare_artifact"], "declaration")

    def result(call):
        return one([r["result"] for r in turn if r.get("tool_name") == call["name"]
                    and r["tool_call_id"] == call["tool_call_id"] and r.get("success", call["name"] == "declare_artifact")], "result")

    data = json.loads(result(decl))
    require(json.loads(decl["arguments"])["path"] == data["path"] == name
            and data["version_id"] == "version-" + str(version["id"])
            and data["sha256"] == version["sha"] and not data["unchanged"], "invalid declaration")
    command = name if tool == "run_shell" else "python3 analyze_measurements.py"
    execution = one([c for c in calls if c["name"] == tool and command in c["arguments"]], "writer")
    output = result(execution)
    require(calls.index(execution) < calls.index(decl) and "Exit Code: 0" in output
            and any(t["name"] == tool and t["id"] == execution["tool_call_id"]
                    for t in version["tools"]), "missing writer linkage")
    return output


def verify_inline(folder, rows, ids, versions):
    require(len(versions) == 2 and len({v["turn"] for v in versions}) == 2, "unexpected versions")
    for i, v in enumerate(versions):
        name = "findings-" + "ab"[i] + ".md"
        validate_version(folder, rows, v, ids[i], name, "run_shell")
        require(v["text"].strip() == "# INLINE-CARDS-FINDING-" + "AB"[i], "wrong marker")
    for i in (1, 2, 3):
        require(read(folder, "catalog" + str(i))["versions"] == versions[:i], "unstable catalog")
    require(not any(m.get("call") for m in rows if m.get("request_id") == ids[2]), "third-turn tool")
    for suffix in ("2", "3", "Reload"):
        state = read(folder, "buttons" + suffix)
        cards, replies = state["cards"], state["answers"]
        require(len(cards) == 2 and len(replies) == (2 if suffix == "2" else 3), "lost cards or turns")
        for i, card in enumerate(cards):
            y = card["box"]["y"]
            require(card["count"] == 1 and card["visible"] and replies[i]["box"]["y"] < y
                    and (i+1 == len(replies) or y < replies[i+1]["box"]["y"]), "wrong anchor")
        if len(replies) == 3:
            require("2" in replies[2]["tail"], "missing answer")
    require("INLINE-CARDS-FINDING-A" in read(folder, "reader")["render"], "missing preview")
    return dict(cards=2, reload=True, thirdTurnArtifacts=0)


def verify_j5(folder, rows, ids, versions):
    name = "analysis_report.md"
    version = one(versions, "version")
    output = validate_version(folder, rows, version, ids[0], name, "bash")
    form, step, entry, ui, reader = [read(folder, n) for n in
                                     ("submitted", "timeline", "entry", "ui", "reader")]
    require(form["enabled"] and 0 <= form["stopVisible"]-form["at"] <= 30
            and step["visible"] and "Bash" in step["step"], "missing stop or code step")
    require(entry["visible"] and name in entry["title"] and name in ui["answer"]
            and name in reader["render"] and "Measurement Analysis Report" in reader["render"],
            "missing report in catalog, answer or preview")
    files = folder / "smoke-verified"
    script = one([m["call"] for m in rows if m.get("call", {}).get("name") == "write_file"], "script")
    require(json.loads(script["arguments"])["content"].encode() == (files/"analyze_measurements.py").read_bytes(),
            "script mismatch")
    with (files/"measurements.csv").open(encoding="utf-8", newline="") as fp:
        values = [float(r["value_mm"]) for r in csv.DictReader(fp)]
    require(len(values) == 12 and str(values) in output, "data mismatch")
    stats = dict(mean=statistics.mean(values), sample_sd=statistics.stdev(values),
                 population_sd=statistics.pstdev(values))
    for value in stats.values():
        require(all(f"{value:.4f}" in text for text in (output, version["text"], reader["render"])),
                "statistics mismatch")
    return dict(n=len(values), **stats)


def verify(folder):
    usage = check(folder)
    rows, ids = inputs(folder)
    catalog = read(folder, "catalog")
    versions = catalog["versions"]
    require(catalog["sid"] == read(folder, "setup")["sessions"][0]
            and read(folder, "reader")["source"] == versions[0]["text"], "unlinked reader")
    details = (verify_inline if folder.name == "inline" else verify_j5)(folder, rows, ids, versions)
    return dict(**usage, **details)


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    print(json.dumps({k: verify(root/k) for k in ("inline", "j5")}, indent=2))
