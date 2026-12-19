"""Extract observations from saved traces without assigning a CI verdict."""
import json
import sys
from pathlib import Path


def check(root):
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))
    def terminal(name):
        return [e["status"] for e in read(name + "/trace.json") if e.get("event_type") == "chat.request_completed"]
    def execution(name):
        return [e["state"] for e in read(name + "/runtime.json")["executions"] if e["work_kind"]=="chat_stream"]

    pong = read("response/setup.json")["marker"]
    upload = read("upload/setup.json")["marker"]
    approval = read("tool/setup.json")["marker"]
    return dict(
        exactPong=any(e.get("event_type")=="chat.final" and e["content"]==pong
                      for e in read("response/trace.json")),
        pongTerminal=terminal("response"),
        earlyStop=terminal("early-stop"), earlyRuntime=execution("early-stop"),
        streamRetry=terminal("cancel"), streamRuntime=execution("cancel"),
        permissionPrompt=any(e.get("event_type")=="chat.ask_user_question" for e in read("tool/trace.json")),
        exactPermissionMarker=any(e.get("event_type")=="chat.final" and approval in e["content"]
                                  for e in read("tool/trace.json")),
        inputCsv=(root / "upload" / f"desktop-real-{upload}.csv").read_bytes()
                 == f"id,value\n1,{upload}\n".encode(),
    )


if __name__ == "__main__":
    print(json.dumps(check(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).parent / "smoke"), indent=2))
