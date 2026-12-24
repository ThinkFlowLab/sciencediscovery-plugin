import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import reviewer, lab


def report_state(text):
    note = "论文 A 报告提升 10%。"
    paper = {"identifier": "doi:10.1/a", "title": "Paper A", "year": 2026}
    version = {
        "id": 2,
        "branch": 0,
        "stage": "report",
        "file": None,
        "time": "2026-12-20T00:00:00+00:00",
        "text": text,
        "sha": lab.digest(text),
        "sources": [note],
        "note_ids": {lab.digest(note): "note-1"},
        "citations": [paper],
        "inputs": [],
        "reference_schema": 1,
    }
    state = {
        "active": 0,
        "branches": [{
            "notes": [note],
            "note_ids": {lab.digest(note): "note-1"},
            "citations": {note: paper},
        }],
        "versions": [version],
    }
    return state, version


class Reviewer(unittest.IsolatedAsyncioTestCase):
    def test_validate_and_key_binding(self):
        state, v = report_state("A 10% [evidence1].")
        self.assertEqual(reviewer.parse_key(
            f"reviewer_run_deep_{v['id']}_{v['sha'][:16]}"
        ), ("deep", 2, v["sha"][:16]))
        self.assertIsNone(reviewer.parse_key("reviewer_run_quick_bad"))
        self.assertIsNone(reviewer.validate(v))
        self.assertIs(reviewer.find_version(state, v["id"], v["sha"][:16]), v)
        self.assertIsNone(reviewer.find_version(state, v["id"], "0" * 16))
        self.assertIn("部分正文", reviewer.validate(dict(v, cut=True)))
        self.assertIn("校验失败", reviewer.validate(dict(v, text="changed")))
        self.assertIn("没有可审查", reviewer.validate(dict(v, text="  ")))

    def test_format_precheck_and_citations(self):
        state, v = report_state("结果提升 10% [evidence1]。")
        clean = reviewer.precheck(state, v)
        self.assertEqual(clean["findings"], [])
        self.assertIn("evidence_links", clean["checks"])
        bad = dict(v, text="结果提升 10% [evidence1]，见 [1]。",
                   sha=lab.digest("结果提升 10% [evidence1]，见 [1]。"))
        state, bad = report_state(bad["text"])
        result = reviewer.precheck(state, bad)
        self.assertTrue(any("编号引用" in x for x in result["findings"]))
        missing = report_state("结果提升 10%，见 [evidence9]。")
        state, version = missing
        result = reviewer.precheck(state, version)
        self.assertTrue(any("缺少可回读" in x for x in result["findings"]))

    def test_deep_review_does_not_require_memory_graph(self):
        """Reviewer only needs frozen version records, not the optional graph."""
        state, v = report_state("结论有证据支持 [evidence1]。")
        state["graph_disabled"] = True
        state["_graph_off"] = True
        messages = reviewer.build_messages(state, v, "deep")
        payload = json.loads(messages[1]["content"])
        self.assertEqual(payload["evidence"][0]["label"], "evidence1")
        self.assertIn("论文 A 报告提升 10%。", payload["evidence"][0]["text"])
        # A version with no captured evidence still produces a bounded review
        # request; the model must then report missing evidence instead of
        # inventing external sources.
        bare = dict(v, sources=[], citations=[], inputs=[], reference_schema=0)
        bare_state = dict(state, versions=[bare])
        payload = json.loads(reviewer.build_messages(bare_state, bare, "deep")[1]["content"])
        self.assertEqual(payload["evidence"], [])
        self.assertIn("未提供证据之外的资料", payload["not_checked"])

    def test_payload_is_bounded_and_keeps_report_as_data(self):
        report = "秘密报告内容。" * 3000
        state, v = report_state(report)
        messages = reviewer.build_messages(state, v, "quick")
        self.assertNotIn("秘密报告内容", messages[0]["content"])
        payload = json.loads(messages[1]["content"])
        self.assertTrue(payload["report"]["truncated"])
        self.assertLessEqual(len(payload["report"]["text"]), 6000)
        self.assertEqual(payload["evidence"][0]["label"], "evidence1")
        self.assertIn("format_checks", payload)
        self.assertIn("ACCEPT_AND_PROCEED", messages[0]["content"])

    def test_parse_json_variants_and_limits(self):
        parsed = reviewer.parse(
            "```json\n"
            '{"decision":"REVISE","summary":"需要补充对照","findings":['
            '{"severity":"high","location":"结论","issue":"缺少对照","advice":"补充对照"},'
            '{"severity":"unknown","issue":"引用位置不清"}],'
            '"not_checked":["实验复算"]}\n```',
            "quick",
        )
        self.assertEqual(parsed["decision"], "REVISE_AND_RETRY")
        self.assertEqual(len(parsed["findings"]), 2)
        self.assertEqual(parsed["findings"][1]["severity"], "warning")
        self.assertEqual(parsed["findings"][1]["status"], "open")
        self.assertEqual(parsed["findings"][1]["message"], "引用位置不清")
        gaps = {gap["check"]: gap["reason"] for gap in parsed["notChecked"]}
        self.assertEqual(gaps["computation"], "实验复算")
        self.assertIn("claim_support", gaps)
        self.assertIn("reason", parsed["notChecked"][0])
        payload = {"decision": "ACCEPT_AND_PROCEED", "summary": "通过",
                   "findings": [{"issue": str(i)} for i in range(9)]}
        capped = reviewer.parse(json.dumps(payload), "quick")
        self.assertEqual(len(capped["findings"]), 4)
        self.assertIn("claim_support", {gap["check"] for gap in capped["notChecked"]})
        self.assertIn("computation", {gap["check"] for gap in capped["notChecked"]})
        with self.assertRaises(reviewer.ReviewError):
            reviewer.parse("not json", "quick")
        with self.assertRaises(reviewer.ReviewError):
            reviewer.parse('{"decision":"MAYBE","summary":"x"}', "quick")
        with self.assertRaises(reviewer.ReviewError):
            reviewer.parse('{"decision":"ACCEPT_AND_PROCEED","summary":""}', "quick")
        with self.assertRaises(reviewer.ReviewError):
            reviewer.parse('{"decision":"ACCEPT_AND_PROCEED","summary":"x",'
                           '"findings":"bad"}', "quick")

    async def test_run_model_binds_version_and_checks_reply(self):
        state, v = report_state("结果提升 10% [evidence1]。")
        job = reviewer.start_job(state, v, "quick", "local")
        fake = SimpleNamespace(invoke=None)

        async def invoke(messages):
            self.assertEqual(len(messages), 2)
            return SimpleNamespace(
                finish_reason="stop",
                content=json.dumps({
                    "decision": "ACCEPT_AND_PROCEED",
                    "summary": "引用与证据对应。",
                    "findings": [],
                    "not_checked": ["数值复算"],
                }, ensure_ascii=False),
            )

        fake.invoke = invoke
        with patch.object(reviewer.assist, "configured_model", return_value=fake) as factory:
            result = await reviewer.run_model(state, v, "quick", "local", job)
        factory.assert_called_once_with("local")
        self.assertEqual(result["id"], job["id"])
        self.assertEqual(result["versionId"], v["id"])
        self.assertEqual(result["sha"], v["sha"])
        self.assertEqual(result["decision"], "ACCEPT_AND_PROCEED")
        self.assertEqual(result["status"], "completed")
        self.assertIn("formatChecks", result)

        async def broken(messages):
            return SimpleNamespace(finish_reason="length", content="partial")

        fake.invoke = broken
        with patch.object(reviewer.assist, "configured_model", return_value=fake):
            with self.assertRaises(reviewer.ReviewError):
                await reviewer.run_model(state, v, "quick", "local", job)

    def test_save_result_history_and_stale(self):
        state, v = report_state("A [evidence1].")
        first = {"id": "r1", "versionId": v["id"], "sha": v["sha"],
                 "status": "completed", "decision": "ACCEPT_AND_PROCEED"}
        second = {"id": "r2", "versionId": v["id"], "sha": v["sha"],
                  "status": "completed", "decision": "REVISE_AND_RETRY"}
        self.assertTrue(reviewer.save_result(state, v["id"], v["sha"], None, first))
        self.assertFalse(reviewer.save_result(state, v["id"], v["sha"], "wrong", second))
        self.assertEqual(v["reviewer"]["id"], "r1")
        second_job = {"id": "r2", "versionId": v["id"], "sha": v["sha"],
                      "level": "quick", "status": "running"}
        reviewer.begin_job(v, second_job)
        self.assertEqual(v["reviewer_history"][-1]["id"], "r1")
        self.assertTrue(reviewer.save_result(state, v["id"], v["sha"], "r2", second))
        self.assertEqual(reviewer.current(v)["status"], "completed")
        self.assertEqual(reviewer.current(v, live=True)["status"], "completed")
        v["reviewer"] = dict(second_job)
        self.assertEqual(reviewer.current(v)["status"], "interrupted")
        self.assertEqual(reviewer.current(v, live=True)["status"], "running")
        v["text"] = "changed"
        self.assertEqual(reviewer.current(v)["status"], "stale")
        self.assertFalse(reviewer.save_result(state, 99, v["sha"], None, first))

    async def test_extension_handler_runs_and_persists_review(self):
        from package.plugins.research import extension as ui
        state, v = report_state("结果提升 10% [evidence1]。")
        state.update({
            "page": "versions",
            "version": v["id"],
            "detail": "read",
            "tools": [],
            "mcp": None,
        })
        v.update({
            "previous": None,
            "path": ["主问题", "报告"],
            "turn": "turn-1",
        })
        saved = json.loads(json.dumps(state))
        version = 1

        async def get(ref):
            return SimpleNamespace(exists=True, version=version, value=json.loads(json.dumps(saved)))

        async def put(ref, value, *, expected_version):
            nonlocal version, saved
            if expected_version != version:
                return SimpleNamespace(is_set=False)
            version += 1
            saved = json.loads(json.dumps(value))
            return SimpleNamespace(is_set=True)

        ops = SimpleNamespace(
            session_context=SimpleNamespace(session_id="s1", metadata={"user_id": "u1"}),
            state=SimpleNamespace(get=get, set=put),
            ui=SimpleNamespace(render=AsyncMock()),
        )
        target = ui.RenderTarget("s1", ui.PANEL, ui.PKG, "notebook")
        event = SimpleNamespace(
            event_input=SimpleNamespace(
                target=target,
                payload={"action_id": f"reviewer_run_quick_{v['id']}_{v['sha'][:16]}"},
            )
        )
        fake = SimpleNamespace(invoke=AsyncMock(return_value=SimpleNamespace(
            finish_reason="stop",
            content=json.dumps({
                "decision": "REVISE_AND_RETRY",
                "summary": "引用需要核对。",
                "findings": [{"severity": "high", "issue": "缺少对照"}],
            }, ensure_ascii=False),
        )))
        plugin = ui.Research()
        next_handler = AsyncMock(return_value=SimpleNamespace(accepted=True))
        with patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}), \
                patch.object(reviewer.assist, "session_model", AsyncMock(return_value="local")), \
                patch.object(reviewer.assist, "configured_model", return_value=fake):
            await plugin.handle(event, ops, next_handler)
        result = saved["versions"][0]["reviewer"]
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["decision"], "REVISE_AND_RETRY")
        self.assertEqual(result["sha"], v["sha"])
        self.assertGreaterEqual(ops.ui.render.await_count, 2)
        self.assertEqual(plugin.reviewer_busy, set())
        self.assertEqual(plugin.reviewer_jobs, {})

    def test_error_text_is_safe(self):
        self.assertEqual(reviewer.error_text(reviewer.ReviewError("格式无效")), "格式无效")
        self.assertIn("超时", reviewer.error_text(TimeoutError()))
        self.assertIn("调用失败", reviewer.error_text(RuntimeError("secret sk-123")))
        self.assertEqual(reviewer.error_text(ValueError("请在设置中确认模型")),
                         "请在设置中确认模型")
