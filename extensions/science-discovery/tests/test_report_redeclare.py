"""Re-declaring a report keeps still-cited source aliases (SD inheritedReferences)."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import lab, recovery, report_files, extension


def previous_version(text, claims, inputs):
    return dict(
        id=2, branch=0, stage="report", file="reports/report.md", turn="old",
        time="2026-12-20T00:00:00+00:00", text=text, sha=lab.digest(text),
        sources=[], citations=[], file_claims=claims, inputs=inputs,
        reference_schema=1, path=["Q", "report"], artifacts=None,
    )


class InheritedReferences(unittest.TestCase):
    def test_keeps_only_aliases_still_present_in_body(self):
        claims = [dict(text="10%", aliases=["sourcefile1", "sourcefile2"]),
                  dict(text="20%", aliases=["sourcefile2"])]
        inputs = [
            dict(id=1, sha=lab.digest("a"), sourcefile=True, alias="sourcefile1"),
            dict(id=3, sha=lab.digest("b"), sourcefile=True, alias="sourcefile2"),
        ]
        previous = previous_version("[sourcefile1] [sourcefile2]", claims, inputs)
        inherited = report_files.inherited(previous, "new body cites [sourcefile1] only")
        self.assertEqual([i["alias"] for i in inherited["inputs"]], ["sourcefile1"])
        self.assertEqual(inherited["file_claims"], [dict(text="10%", aliases=["sourcefile1"])])
        self.assertEqual(inherited["reference_schema"], 1)

    def test_no_inheritance_when_no_old_alias_remains(self):
        previous = previous_version(
            "[sourcefile1]",
            [dict(text="10%", aliases=["sourcefile1"])],
            [dict(id=1, sha=lab.digest("a"), sourcefile=True, alias="sourcefile1")],
        )
        self.assertIsNone(report_files.inherited(previous, "plain text"))
        self.assertIsNone(report_files.inherited(previous, "[sourcefile2] new alias"))
        self.assertIsNone(report_files.inherited(None, "[sourcefile1]"))
        self.assertIsNone(report_files.inherited(
            dict(previous, file_claims=None), "[sourcefile1]"))


class RedeclareFlow(unittest.IsolatedAsyncioTestCase):
    async def declare(self, text):
        state = extension.unpack(SimpleNamespace(exists=False))
        state["mode"] = "report"
        state["versions"] = [
            dict(id=1, branch=0, stage="upload", file="uploads/data.txt", turn="upload",
                 time="2026-12-20T00:00:00+00:00",
                 source_mime="text/plain", text="source data",
                 sha=lab.digest("source data"), sources=[], citations=[]),
            previous_version(
                "old [sourcefile1]",
                [dict(text="10%", aliases=["sourcefile1"])],
                [dict(id=1, sha=lab.digest("source data"), sourcefile=True,
                      alias="sourcefile1")],
            ),
        ]
        state["seq"] = 2
        turn = dict(request_id="req-1", user_query="rewrite the report",
                    trace=[])
        sid = ("u1", "sess-1")
        host = SimpleNamespace(
            sid=lambda ops: sid,
            inflight={sid: turn},
        )
        ops = SimpleNamespace(
            session_context=SimpleNamespace(
                session_id="sess-1", metadata={"user_id": "u1"}),
            tool=SimpleNamespace(check=AsyncMock(return_value=SimpleNamespace(
                decision="allow"))),
            session=SimpleNamespace(read_file=AsyncMock(return_value={
                "status": "ready",
                "file": {"content": text, "mimeType": "text/markdown"},
            })),
        )
        snap = SimpleNamespace(exists=True, version=1, value=deepcopy(state))
        saved = {}

        async def put(_ops, _ref, value, *, expected_version):
            saved["value"] = deepcopy(value)
            return SimpleNamespace(is_set=True)

        with patch.object(recovery, "get", AsyncMock(return_value=snap)), \
                patch.object(recovery, "put", put):
            result = await report_files.declare(
                host, ops, turn, {"path": "reports/report.md",
                                  "artifact_id": "result-2",
                                  "base_version_id": "version-2"})
        return result, saved.get("value")

    async def test_redeclare_inherits_claim_and_input_for_remaining_alias(self):
        result, state = await self.declare("new [sourcefile1] report\n")
        self.assertNotIn("error", result)
        self.assertFalse(result["unchanged"])
        version = state["versions"][-1]
        self.assertEqual(version["file_claims"],
                         [dict(text="10%", aliases=["sourcefile1"])])
        self.assertEqual([i["alias"] for i in version["inputs"]], ["sourcefile1"])
        self.assertEqual(version["reference_schema"], 1)

    async def test_redeclare_without_old_aliases_does_not_inherit(self):
        result, state = await self.declare("new report without aliases\n")
        self.assertNotIn("error", result)
        version = state["versions"][-1]
        self.assertNotIn("file_claims", version)
        self.assertNotIn("reference_schema", version)
        self.assertFalse(any(i.get("sourcefile") for i in version.get("inputs", [])))
