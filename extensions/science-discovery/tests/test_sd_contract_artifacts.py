"""Contract tests derived from SD export-history and provenance/artifact tests.

They lock the behaviour the plugin shares with SD (history 200-cap/order/
resave/forget/corrupt-load; immutable versions, restore-as-new-version, diff,
frozen citations and inherited report references). SD's project-level CAS
artifact catalog and execution provenance remain a separate parity gap.
"""
import json, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import export_history, lab, report_files, report_refs, version_diff


def version(ident, text="body", **more):
    item = dict(id=ident, branch=0, stage="report", file=None, turn="t"+str(ident),
                time="2026-12-20T00:00:00+00:00", text=text, sha=lab.digest(text),
                sources=[], citations=[], path=["Q"])
    item.update(more)
    return item


class SDExportHistoryContract(unittest.TestCase):
    def row(self, ident, saved="2026-12-20T00:00:00+00:00", **more):
        base = dict(id=ident, token="token-"+ident, filename=ident+".sdresearch",
                    bytes=1024, savedAt=saved, path="")
        base.update(more)
        return base

    def test_missing_or_corrupt_history_reads_as_empty(self):
        self.assertEqual(export_history.sanitize(None), [])
        self.assertEqual(export_history.sanitize("not-a-list"), [])
        self.assertEqual(export_history.sanitize([{"id": ""}]), [])

    def test_a_finished_export_is_recorded_and_reloaded_from_json(self):
        rows = export_history.record([], self.row(
            "task-1", level="complete", sessionId="s1", sessionTitle="晶体结构分析"))
        reloaded = json.loads(json.dumps(rows))
        self.assertEqual(export_history.sanitize(reloaded)[0]["id"], "task-1")
        self.assertEqual(rows[0]["level"], "complete")

    def test_re_saving_the_same_task_updates_its_row(self):
        rows = export_history.record([], self.row("task-1"))
        rows = export_history.record(rows, self.row("task-1", bytes=2048,
                                                     token="token-new",
                                                     saved="2026-12-21T00:00:00+00:00"))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["bytes"], rows[0]["token"]), (2048, "token-new"))

    def test_rows_stay_newest_first_and_oldest_fall_off_the_bound(self):
        rows = []
        for i in range(205):
            rows = export_history.record(rows, self.row(
                f"t{i}", saved=f"2026-12-20T00:{i//60:02d}:{i%60:02d}+00:00"))
        self.assertEqual(len(rows), export_history.LIMIT)
        self.assertEqual(rows[0]["id"], "t204")

    def test_forget_drops_only_the_record(self):
        rows = export_history.record([], self.row("a"))
        rows = export_history.record(rows, self.row("b"))
        kept, found = export_history.forget(rows, "a")
        self.assertTrue(found)
        self.assertEqual([r["id"] for r in kept], ["b"])


class SDVersionProvenanceContract(unittest.TestCase):
    def test_artifact_saves_create_immutable_versions(self):
        state = dict(mode="report", active=0, branches=[dict(name="Q", notes=[])], versions=[], seq=0)
        lab.save(state, "t1", "first body")
        lab.save(state, "t2", "second body")
        v1, v2 = state["versions"]
        self.assertNotEqual(v1["sha"], v2["sha"])
        self.assertEqual(v1["sha"], lab.digest("first body"))
        self.assertEqual(v2["sha"], lab.digest("second body"))
        self.assertEqual(v2["previous"], v1["sha"])

    def test_restore_creates_new_version_and_keeps_old(self):
        state = dict(mode="report", active=0, branches=[dict(name="Q", notes=[])], versions=[], seq=0)
        lab.save(state, "t1", "v1")
        lab.save(state, "t2", "v2")
        changed = lab.restore(state, 1)
        self.assertTrue(changed)
        self.assertEqual(len(state["versions"]), 3)
        self.assertNotEqual(state["versions"][-1]["id"], 1)
        self.assertEqual(state["versions"][-1]["restored_from"], 1)
        self.assertEqual(state["versions"][0]["text"], "v1")

    def test_version_diff_shows_removed_and_added_lines(self):
        before = version(1, "Original value.")
        after = version(2, "Corrected value with units.")
        rows = list(version_diff.changes(before["text"], after["text"]))
        self.assertTrue(any(row[0] == "removed" and row[3] == "Original value." for row in rows))
        self.assertTrue(any(row[0] == "added" and row[3] == "Corrected value with units." for row in rows))

    def test_report_version_freezes_sources_and_citations(self):
        branch = dict(name="Q", notes=["note A", "42 · Paper"], citations={
            "42 · Paper": dict(identifier="42", title="Paper")})
        state = dict(mode="report", active=0, branches=[branch], versions=[], seq=0)
        lab.save(state, "t1", "report")
        v = state["versions"][0]
        self.assertEqual(v["sources"], ["note A", "42 · Paper"])
        branch["notes"].clear()
        self.assertEqual(v["sources"], ["note A", "42 · Paper"])
        self.assertEqual(list(report_refs.cited(state, v)), [])

    def test_redeclare_inherits_old_refs_when_new_alias_appears(self):
        prev = version(1, "[sourcefile1] old", file="r.md", stage="report",
                       file_claims=[dict(text="claim", aliases=["sourcefile1"])],
                       inputs=[dict(id=1, sha="a"*64, sourcefile=True, alias="sourcefile1")],
                       reference_schema=1)
        out = report_files.inherited(prev, "[sourcefile1] revised [sourcefile2]")
        self.assertIsNotNone(out)
        self.assertEqual([i["alias"] for i in out["inputs"]], ["sourcefile1"])
