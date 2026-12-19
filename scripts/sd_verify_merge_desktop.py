"""Check 0.9.244 real desktop observations for ten merge cases, independently of upstream CI."""
from hashlib import sha256
import json
from pathlib import Path
import sys

import sd_check_basic_inputs as basic
import sd_verify_quick as quick
import sd_verify_runner as runner
from sd_verify_host_usage import one, require


def read(folder, name):
    return json.loads((folder / (name + ".json")).read_bytes())


def declaration(folder):
    trace = read(folder, "trace")
    version = read(folder, "before")
    first, second = (t["request_id"] for t in trace if t["role"] == "user")
    call = one([t for t in trace if t.get("call", {}).get("name") == "declare_artifact"], "declaration")
    result = one([t for t in trace if t.get("tool_name") == "declare_artifact"], "registration")
    receipt = json.loads(result["result"])
    filename = read(folder, "setup")["marker"] + ".md"
    final = one([t for t in trace if t["request_id"] == first and t.get("event_type") == "chat.final"],
                "first final")
    require(first != second and first == call["request_id"] == result["request_id"]
            and call["call"]["tool_call_id"] == result["tool_call_id"]
            and receipt["artifact_id"] and receipt["version_id"] == "version-" + str(version["id"])
            and receipt["path"] == filename == version["file"] == json.loads(call["call"]["arguments"])["path"]
            and read(folder, "setup")["marker"] in version["text"] and filename in final["content"]
            and receipt["sha256"] == version["sha"] and not any(
                t.get("call") and t["request_id"] == second for t in trace), "delivery mismatch")
    ui = read(folder, "ui")
    require(ui["session"] == read(folder, "setup")["sessions"][0]
            and ui["label"] == filename + " · v" + str(version["id"]), "reader identity")


def verify(root):
    upstream = root / "upstream"
    for name, digest in [
        ("journey-runner-recovery-real.real.spec.ts", "9d2812343d58db8ef0e4e2c705aba260d6aea6a99c5aefd2d825c4aba095cc24"),
        ("reviewer.real.spec.ts", "1d7bc73d58257080f913c935a16eb0bccba16f78b91556ab7d508ae6bcc51d8d"),
    ]:
        require(sha256((upstream / name).read_bytes()).hexdigest() == digest, "wrong source")
    require(read(root, "installed")["package_sha256"] ==
            "9acd352b7ce24834a42a2cd89cc87af24dbc0900f2c995271d66122ccbd536aa", "wrong package")
    results = basic.audit(root, upstream / "journey-basic-real-api.real.spec.ts")
    checks = {
        "response": "ready streamed",
        "tool": "markerReported toolToModel runShell runShellInModelHistory exactCommand",
        "files": "markerReported byteCheck",
        "memory": "markerRecalled reopened historyInRequest",
        "workspace": "sameProject distinctRoots usedRelativePath byteCheck",
        "artifact": "fileRetained retainedVersion readerExact",
        "cancel": "firstIn60 cancelled accepted continued cancelledWithin30 noQueuedOrRunning "
                  "completedTurnMetered executionCancelled",
    }
    for name, fields in checks.items():
        case = results[name]
        expected = ["success"] * len(basic.INDICES[name])
        if name == "cancel":
            expected[0] = "cancelled"
            require(not case["cancellationMismatch"] and not case["answerAfterInterrupt"], "mixed terminal")
        else:
            require(case["perRunUsage"] and case["meteredCalls"] > 0, name + " usage")
        require(case["terminal"] == expected and case["exactPrompt"] and case["finishWithin120"]
                and not case["unexpectedDelegationOrSearch"]
                and all(case[key] for key in fields.split()), name + " incomplete")
    require(results["artifact"]["versionCount"] == 1, "unexpected version count")
    declaration(root / "artifact")
    for name in ("finish", "wait"):
        results[name] = runner.verify(root, name)
    results["quick"] = quick.verify(root)
    require(len({read(root / n, "setup")["sessions"][0] for n in results}) == 10, "session reuse")
    return dict(desktopBehaviors=len(results), upstreamCI="not_executed", evidence=results)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1])), ensure_ascii=False, indent=2))
