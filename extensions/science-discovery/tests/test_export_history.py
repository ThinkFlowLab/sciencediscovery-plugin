import json
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import export_history, diagram, extension


def row(identifier, **overrides):
    base = dict(
        id=identifier,
        token="token-" + identifier,
        filename=identifier + ".sdresearch",
        bytes=1024,
        savedAt="2026-12-20T00:00:00+00:00",
        path="",
    )
    base.update(overrides)
    return base


class MemoryState:
    def __init__(self):
        self.values = {}
        self.versions = {}

    async def get(self, ref):
        if ref.key not in self.values:
            return SimpleNamespace(exists=False, version=0, value=None)
        return SimpleNamespace(exists=True, version=self.versions.get(ref.key, 0),
                               value=deepcopy(self.values[ref.key]))

    async def set(self, ref, value, *, expected_version):
        current = self.versions.get(ref.key, 0)
        if expected_version != current:
            return SimpleNamespace(is_set=False)
        self.versions[ref.key] = current + 1
        self.values[ref.key] = deepcopy(value)
        return SimpleNamespace(is_set=True)


def ops_for(state):
    return SimpleNamespace(
        session_context=SimpleNamespace(
            session_id="sess-1",
            metadata={"user_id": "u1", "project_id": "proj-1"},
        ),
        state=state,
        ui=SimpleNamespace(render=AsyncMock()),
    )


class ExportHistoryRules(unittest.TestCase):
    def test_newest_first_and_bounded_to_200(self):
        rows = []
        for i in range(205):
            rows = export_history.record(rows, row(
                f"task-{i}", savedAt=f"2026-12-20T00:{i // 60:02d}:{i % 60:02d}+00:00"))
        self.assertEqual(len(rows), export_history.LIMIT)
        self.assertEqual(rows[0]["id"], "task-204")
        self.assertEqual(rows[-1]["id"], "task-5")

    def test_same_task_updates_row_instead_of_duplicating(self):
        rows = export_history.record([], row("task-1", bytes=1024))
        rows = export_history.record(rows, row(
            "task-1", bytes=2048, token="token-new", savedAt="2026-12-21T00:00:00+00:00"))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["bytes"], 2048)
        self.assertEqual(rows[0]["token"], "token-new")

    def test_forget_removes_only_the_record(self):
        rows = export_history.record([], row("a"))
        rows = export_history.record(rows, row("b"))
        kept, found = export_history.forget(rows, "a")
        self.assertTrue(found)
        self.assertEqual([x["id"] for x in kept], ["b"])
        again, found = export_history.forget(kept, "a")
        self.assertFalse(found)

    def test_visible_filters_by_project_and_query(self):
        rows = export_history.record([], row(
            "a", projectId="p1", sessionTitle="晶体结构分析",
            filename="first.sdresearch"))
        rows = export_history.record(rows, row(
            "b", projectId="p2", sessionTitle="文献调研",
            filename="second.sdresearch"))
        self.assertEqual([x["id"] for x in export_history.visible(rows, "", "p2")], ["b"])
        self.assertEqual([x["id"] for x in export_history.visible(rows, "晶体", "all")], ["a"])
        self.assertEqual(export_history.visible(rows, "nomatch"), [])

    def test_corrupt_or_incomplete_rows_are_dropped(self):
        rows = export_history.sanitize([
            {"id": "", "token": "t", "filename": "f", "bytes": 1, "savedAt": "x"},
            {"id": "ok", "token": "t2", "filename": "f2", "bytes": 2, "savedAt": "x"},
            row("bad-bytes", bytes=True),
        ])
        self.assertEqual([x["id"] for x in rows], ["ok"])

    def test_bytes_formatting(self):
        self.assertEqual(export_history.format_bytes(512), "512 B")
        self.assertEqual(export_history.format_bytes(1536), "1.5 KiB")
        self.assertEqual(export_history.format_bytes(2 * 1024**2), "2.0 MiB")


class ExportHistoryHost(unittest.IsolatedAsyncioTestCase):
    async def click_export(self, ops, state, plugin_state, key="export_sd"):
        state.values[extension.STATE.key] = deepcopy(plugin_state)
        state.versions[extension.STATE.key] = 1
        target = extension.RenderTarget("sess-1", extension.PANEL, extension.PKG, "notebook")
        event = SimpleNamespace(
            event_type="ui.click",
            event_input=SimpleNamespace(
                target=target, payload={"action_id": key},
            ),
        )
        await extension.Research().handle(
            event, ops, AsyncMock(return_value=SimpleNamespace(accepted=True)))

    async def test_export_page_records_download_history(self):
        state = MemoryState()
        ops = ops_for(state)
        with patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}):
            plugin_state = dict(
                mode="analysis", active=0, branches=[dict(name="Q", notes=[])],
                page="versions", versions=[], model=None, tools=[], mcp=None,
            )
            await self.click_export(ops, state, plugin_state)
        rows = await export_history.load(ops)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["filename"], "ScienceDiscovery.sdresearch")
        self.assertGreater(rows[0]["bytes"], 0)
        self.assertEqual(rows[0]["level"], "necessary")

    async def test_reopening_same_export_keeps_one_history_row(self):
        state = MemoryState()
        ops = ops_for(state)
        with patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}):
            plugin_state = dict(mode="analysis", active=0,
                                branches=[dict(name="Q", notes=[])], page="versions")
            await export_history.remember(ops, row("tok-2"))
            await export_history.remember(ops, row("tok-2", bytes=2048))
        rows = await export_history.load(ops)
        self.assertEqual([x["id"] for x in rows], ["tok-2"])
        self.assertEqual(rows[0]["bytes"], 2048)

    async def test_remove_action_refreshes_history_page(self):
        state = MemoryState()
        ops = ops_for(state)
        with patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}):
            await export_history.remember(ops, row("tok-a", projectId="proj-1"))
            await export_history.remember(ops, row("tok-b", projectId="proj-1"))
            plugin_state = dict(
                mode="analysis", active=0, branches=[dict(name="Q", notes=[])],
                page="export_history",
            )
            state.values[extension.STATE.key] = deepcopy(plugin_state)
            state.versions[extension.STATE.key] = 1
            target = extension.RenderTarget("sess-1", extension.PANEL, extension.PKG, "notebook")
            event = SimpleNamespace(
                event_type="ui.click",
                event_input=SimpleNamespace(
                    target=target,
                    payload={"action_id": "export_history_remove_tok-a"},
                ),
            )
            host = extension.Research()
            await host.handle(event, ops, AsyncMock(return_value=SimpleNamespace(accepted=True)))
        rows = await export_history.load(ops)
        self.assertEqual([x["id"] for x in rows], ["tok-b"])
        self.assertGreaterEqual(ops.ui.render.await_count, 1)

    def test_history_page_lists_rows_with_filter_and_remove(self):
        rows = export_history.sanitize([
            row("tok-a", projectId="proj-1", sessionTitle="晶体结构分析",
                filename="first.sdresearch"),
            row("tok-b", projectId="proj-1", sessionTitle="文献调研",
                filename="second.sdresearch"),
        ])
        state = dict(
            mode="analysis", active=0, branches=[dict(name="Q", notes=[])],
            page="export_history", _export_history_rows=export_history.visible(rows, "文献"),
            _export_history_all=rows, _export_history_projects=export_history.projects(rows),
            export_query="文献", export_filter="all",
        )
        rendered = str(extension.view(extension.PANEL, state))
        self.assertIn("导出记录", rendered)
        self.assertIn("second.sdresearch", rendered)
        self.assertNotIn("first.sdresearch", rendered)
        self.assertIn("export_history_remove_tok-b", rendered)
        self.assertIn("全部项目", rendered)
        state["export_query"] = ""
        self.assertTrue(extension.update(state, "export_search", "晶体"))
        self.assertEqual(state["export_query"], "晶体")
