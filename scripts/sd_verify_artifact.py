"""Verify the recorded public-entry artifact observations. Does not certify upstream CI."""
from pathlib import Path
import hashlib, json, sys


def check(folder):
    def read(key):
        return json.loads((folder / (key + ".json")).read_text(encoding="utf-8"))

    setup = read("setup")
    marker = setup["marker"]
    filename = marker + ".md"
    if not marker or Path(filename).name != filename:
        raise ValueError("Invalid marker")
    trace = read("trace")
    first, second = [e["request_id"] for e in trace if e["role"] == "user"]
    if first == second:
        raise ValueError("Expected distinct turns")
    turns = [[e for e in trace if e.get("request_id") == i] for i in (first, second)]
    calls = [[e["call"] for e in t if e.get("event_type") == "chat.tool_call"] for t in turns]
    events = [e["event_type"] for e in turns[0] if e.get("event_type")]
    sent = [c for c in calls[0] if c["name"] == "send_file_to_user"]
    first_file = read("before")
    data = (folder / "workspace" / filename).read_bytes()
    # A preliminary shell command still fails the strict sequence check.
    # Report the independent content and provenance checks even in that case.
    expected = ["write_file", "read_file", "send_file_to_user"]
    meter = [json.loads(line) for line in (folder / "meter.jsonl").read_text().splitlines()]
    streamed = [e for e in meter if e["event"] == "start" and e.get("stream")]
    checks = {
        "exactDeliveryTrace": [c["name"] for c in calls[0]] == expected,
        "versionReaderMatches": read("ui")["readerText"] == first_file["text"],
        "callIdsMatch": [t["id"] for t in first_file["tools"]] == [c["tool_call_id"] for c in calls[0]],
        "toolUseObserved": len(streamed) >= 5 and all(any(
            e["event"] == "end" and e["num"] == c["num"] and e.get("usage", {}).get("total_tokens", 0) > 0
            for e in meter) for c in streamed),
        "bothCompleted": all([e["status"] for e in t if e.get("event_type") == "chat.request_completed"]
                             == ["success"] for t in turns),
        "reportedFilename": any(e.get("event_type") == "chat.final" and filename in e["content"]
                                for e in turns[0]),
        "fileEvent": "chat.file" in events,
        "hostDelivery": any(e.get("event_type") == "chat.tool_result"
                            and e.get("tool_call_id") == call["tool_call_id"]
                            and e["result"].strip() in ("成功发送 1 个文件", "Sent 1 file(s)")
                            and filename in call["arguments"]
                            for call in sent for e in turns[0]),
        "noFollowUpTools": not calls[1],
        "sameVersion": first_file == read("after") == read("reopened"),
        "versionMatchesFile": first_file["text"].encode() == data and marker.encode() in data
                              and first_file["file"] == filename
                              and hashlib.sha256(data).hexdigest() == first_file["sha"],
        "snapshotCount": read("snapshots")["versionCount"] == 1,
    }
    print(json.dumps(checks, indent=2))
    return all(checks.values())


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "artifact"
    sys.exit(0 if check(path) else 1)
