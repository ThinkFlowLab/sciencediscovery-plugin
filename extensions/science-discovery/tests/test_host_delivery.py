"""Only verified, user-requested file deliveries become SD versions."""
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jiuwenswarm.server.runtime.session.workspace_files import SessionWorkspaceFiles
from package.plugins.research import extension, output_files


class HostDelivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = "work/report.md"
        (self.root / "work").mkdir()
        self.absolute = str(self.root / self.path)
        self.ops = SimpleNamespace(
            session_context=SimpleNamespace(session_id="test-delivery-225"),
            session=SimpleNamespace(read_file=AsyncMock(), root=AsyncMock(return_value=str(self.root))),
        )
        self.state = extension.unpack(SimpleNamespace(exists=False))
        self.pending = dict(user_query="Write the report and declare it as an artifact.", trace=[])
        self.bind(b"real bytes\n")

    def bind(self, data):
        (self.root / self.path).write_bytes(data)
        self.ops.session.read_file.return_value = SessionWorkspaceFiles._read_file(
            self.root, self.path, session_id=self.ops.session_context.session_id
        )

    def record(self, name, data=None, success=True, **args):
        call = SimpleNamespace(tool_name=name, arguments=args)
        outcome = SimpleNamespace(result=SimpleNamespace(success=success, data=data), text="")
        output_files.record_delivery(self.pending, call, name, outcome, output_files.paths(call))

    def write(self, **kwargs):
        self.record("write_file", file_path=self.path, content="real bytes\n", **kwargs)

    def send(self, receipt="Sent 1 file(s)", **kwargs):
        self.record("send_file_to_user", data={"content": receipt},
                    abs_file_path_list=[self.absolute], **kwargs)

    async def save(self):
        return await output_files.save_deliveries(self.ops, self.state, "turn-id", self.pending)

    async def test_delivery_is_idempotent_and_does_not_follow_later_writes(self):
        self.write()
        self.assertFalse(await self.save())
        self.send("成功发送 1 个文件")
        self.assertTrue(await self.save())
        self.assertFalse(await self.save())
        self.bind(b"overwritten")
        self.assertFalse(await self.save())
        version, = self.state["versions"]
        self.assertEqual(version["text"], "real bytes\n")
        self.assertEqual(version["file"], self.path)
        self.assertTrue(version["source_mime"])

    async def test_no_version_for_invalid_receipt_or_different_contents(self):
        self.send()
        self.write()
        self.send(success=False)
        self.send("File missing")
        self.send("Sent 2 file(s)")
        self.assertFalse(await self.save())
        self.ops.session.read_file.assert_not_awaited()
        self.send()
        self.bind(b"changed before capture")
        self.assertFalse(await self.save())

    async def test_no_snapshot_on_plain_save_or_failed_write(self):
        self.write(success=False)
        self.send()
        self.assertFalse(await self.save())
        self.pending["user_query"] = "Save a local copy"
        self.write()
        self.send()
        self.assertFalse(await self.save())
        self.ops.session.read_file.assert_not_awaited()

    async def test_beta1_native_string_result(self):
        self.write()
        name = "send_file_to_user"
        call = SimpleNamespace(tool_name=name, arguments={"abs_file_path_list": [self.absolute]})
        for receipt, expected in [("提交失败", False), ("成功发送 1 个文件", True)]:
            outcome = SimpleNamespace(result=receipt, text=receipt)
            output_files.record_delivery(self.pending, call, name, outcome, output_files.paths(call))
            self.assertEqual(await self.save(), expected)

    async def test_project_metadata_checked_when_completion_lacks_root(self):
        from contextlib import asynccontextmanager
        from unittest.mock import patch

        self.ops.session.root.return_value = None
        self.ops.session_context.metadata = {"user_id": "user"}
        meta = dict(session_id=self.ops.session_context.session_id, user_id="someone-else",
                    channel_id="web", mode="agent", project_id="proj", project_dir=str(self.root))

        @asynccontextmanager
        async def gateway():
            yield AsyncMock(return_value=meta)

        self.write()
        self.send()
        with patch("package.plugins.research.setup_sd.local_gateway", gateway):
            self.assertFalse(await self.save())
            self.ops.session.read_file.assert_not_awaited()
            meta["user_id"] = "user"
            self.assertTrue(await self.save())
            self.ops.session.read_file.assert_awaited_once_with(path=self.path)
