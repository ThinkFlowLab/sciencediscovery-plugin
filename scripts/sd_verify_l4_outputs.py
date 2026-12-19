"""Replay evidence checks for L4 desktop requests, without executing generated code."""
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path

from sd_verify_host_usage import one, require
from sd_verify_native_cases import meter, read


def verify(folder):
    stats = folder.name == "j5"
    spec = "journey-real-request" if stats else "issue-67-34-inline-cards"
    raw = (folder.parent / "upstream" / (spec + ".real.spec.ts")).read_bytes()
    source = raw.decode()
    form, host, rows = [read(folder, f) for f in ("submitted", "host", "trace")]
    sid = read(folder, "setup")["sessions"][0]
    require(form["session"] == sid == host["session_id"] and host["status"] == "done"
            and hashlib.sha256(raw).hexdigest() == form["specHash"], "wrong spec or session")
    prompts = [form["prompt"]]
    if folder.name == "inline":
        path, marker = re.findall(r'\{ name: "([^"]+)", marker: "([^"]+)" \}', source)[0]
        template = re.search(r'const prompt = `([^`]+)`', source)[1]
        require(prompts[0] == template.replace("${name}", path).replace("${marker}", marker),
                "artifact prompt differs from upstream")
    else:
        if folder.name == "inlineplan":
            prompts.append(read(folder, "follow")["prompt"])
        require(all(f'"{q}"' in source for q in prompts), "unexpected prompt")
    users = [m for m in rows if m["role"] == "user"]
    require([m["content"] for m in users] == prompts, "missing or extra user messages")
    runs = [m["request_id"] for m in users]
    require(set(runs) == {r["request_id"] for r in host["executions"]
                          if r["session_id"] == sid and r["state"] == "succeeded"}, "execution mismatch")
    calls = [m["call"] for m in rows if m.get("event_type") == "chat.tool_call"]
    names = [c["name"] for c in calls]
    events = meter(folder)
    streams = [e for e in events if e["event"] == "start" and e["stream"]]
    seconds = []
    for u in users:
        rid = u["request_id"]
        terminal = one([m for m in rows if m.get("event_type") == "chat.request_completed"
                        and m["request_id"] == rid], "terminal")
        seconds.append(round(terminal["timestamp"] - u["timestamp"], 3))
        require(terminal["status"] == "success" and 0 <= seconds[-1] <= (540 if stats else 420),
                "deadline or terminal")
    for group, selected in (("main", [s for s in streams if "run_shell" in s["tools"]]),
                            ("others", [s for s in streams if "run_shell" not in s["tools"]])):
        reported = host["session_usage"][group]
        ends = [one([e for e in events if e["event"] == "end" and e["num"] == s["num"]], "end")
                for s in selected]
        require(reported["calls_total"] == len(ends)
                and reported["input_tokens"] == sum(e["usage"]["prompt_tokens"] for e in ends)
                and reported["output_tokens"] == sum(e["usage"]["completion_tokens"] for e in ends),
                "host and provider usage disagree")
    summary = dict(seconds=seconds, calls=names, usage=host["session_usage"]["main"],
                   otherUsage=host["session_usage"]["others"])
    ui = read(folder, "ui")
    require(ui["session"] == sid and ui["answer"].strip(), "empty UI response")
    if stats:
        require(0 <= form["stopVisible"] - form["at"] <= 30 and form["enabled"], "stop not ready")
        step = read(folder, "timeline")
        require(step["visible"] and "Run shell" in step["step"], "no visible code step")
        files = folder / "smoke-verified"
        for call in calls:
            if call["name"] == "write_file":
                args = json.loads(call["arguments"])
                require((files / Path(args["file_path"]).name).read_bytes() == args["content"].encode(),
                        "written bytes changed")
        with (files / "measurement_data.csv").open() as f:
            values = [float(r["length_mm"]) for r in csv.DictReader(f)]
        avg = math.fsum(values) / len(values)
        ss = math.fsum((v - avg)**2 for v in values)
        numbers = dict(mean_mm=avg, sample_sd_mm=math.sqrt(ss/(len(values)-1)),
                       population_sd_mm=math.sqrt(ss/len(values)))
        result = one([r for r in rows if r.get("tool_name") == "run_shell"], "shell")
        out = json.loads(result["result"])
        require(out["success"] and "Exit Code: 0" in out["output"] and "bash" in names,
                "no executed analysis")
        measured = json.JSONDecoder().raw_decode(out["output"].split("Stdout: ")[1])[0]
        reader = read(folder, "reader")
        path = reader["name"]
        require(path == "measurement_report.md" and path in ui["answer"] and reader["session"] == sid
                and reader["source"].encode() == (files / path).read_bytes()
                and "Measurement Summary Report" in reader["render"], "reader mismatch")
        require(measured["n"] == len(values) and all(math.isclose(v, measured[k], rel_tol=1e-12)
                and f"{v:.4f}" in reader["render"] and f"{v:.4f}" in ui["answer"]
                for k, v in numbers.items()), "wrong statistics")
        catalog = read(folder, "catalog")
        require(catalog["sid"] == sid and any(Path(p).name == path
                for p in catalog["files"][runs[0]].values()), "unlinked preview")
        summary.update(numbers, n=len(values), verifiedPreview=path, versions=len(catalog["versions"]))
    elif folder.name == "inline":
        require((folder / "smoke-verified" / path).read_text().strip() == "# " + marker
                and names.count("tool_search") == 3 and "declare_artifact" not in names
                and all("declare_artifact" not in s["tools"] for s in streams)
                and "declare_artifact" in ui["answer"], "declaration evidence changed")
        summary.update(missingTool="declare_artifact", firstFile=path)
    else:
        child = read(folder, "child")
        e = child["events"]
        require(e == read(folder, "after_switch")["events"] and len({m["subagent_id"] for m in e}) == 1
                and all(m["parent_session_id"] == sid and m["request_id"] == runs[0] for m in e)
                and e[-1]["turn_outcome"] == "completed", "unanchored subagent")
        require(names == ["todo_create", "task_tool", "task_tool", "todo_modify"]
                and all(m["request_id"] == runs[0] for m in rows if "call" in m)
                and len(json.loads(calls[0]["arguments"])["todos"]) == 2
                and [t["status"] for t in json.loads(calls[-1]["arguments"])["todos"]]
                == ["completed", "completed"], "unexpected plan")
        results = [r["result"] for r in rows if r.get("tool_name") == "task_tool"]
        require("not available" in results[0] and '"status":"partial"' in results[1], "lost retry")
        second = read(folder, "second")
        for tag in ("second", "reload", "back"):
            v = read(folder, tag)
            require(v["session"] == sid and v["answers"] == second["answers"] and v["promptPresent"]
                    and "2 + 2 = 4" in v["answers"][0] and "1 + 1 = 2" in v["answers"][1], "lost reply")
        require(read(folder, "expanded") == read(folder, "restored-child")
                and read(folder, "expanded")["childSummary"], "missing child detail")
        summary.update(child=e[-1]["subagent_type"], childStatus=child["toolStatus"], replay=True)
    return summary


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    print(json.dumps({k: verify(root/k) for k in ("j5", "inline", "inlineplan")}, indent=2))
