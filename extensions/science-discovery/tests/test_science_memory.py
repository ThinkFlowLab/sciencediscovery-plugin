"""Scientific memory: declare evidence/claims, trace provenance, delete one node."""
import json
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package.plugins.research import (
    agent_tools as tools,
    extension,
    lab,
    memory,
    report_refs,
    science_memory,
    source_claims,
)


def base_state():
    state = extension.unpack(NS(exists=False))
    state.update(
        mode="report",
        active=0,
        branches=[dict(
            name="Q",
            notes=[],
            citations={
                "10.1/a · Paper A": {
                    "identifier": "10.1/a", "title": "Paper A",
                    "doi": "10.1/a", "url": "https://doi.org/10.1/a",
                },
                "10.1/b · Paper B": {
                    "identifier": "10.1/b", "title": "Paper B",
                    "doi": "10.1/b", "url": "https://doi.org/10.1/b",
                },
            },
        )],
        versions=[],
    )
    return state


class FakeHost:
    def __init__(self, state):
        self.host = extension.Research()
        self.state = deepcopy(state)
        self.version = 0
        self.disabled = False
        self.ops = NS(
            session_context=NS(session_id="sess-mem", metadata={"user_id": "u1"}),
            state=NS(get=self.get, set=self.put),
            ui=NS(render=AsyncMock()),
            tool=NS(check=AsyncMock(return_value=NS(decision="allow")),
                    register=AsyncMock()),
        )
        self.host.inflight[self.host.sid(self.ops)] = dict(
            user_query="生成带引用的研究报告", request_id="req-1", trace=[])
        self.ops.session = NS(read_file=AsyncMock())

    async def get(self, ref):
        if getattr(ref, "scope", "") == "application":
            return NS(exists=True, version=1, value={"disabled": self.disabled})
        return NS(exists=bool(self.state), version=self.version,
                  value=deepcopy(self.state))

    async def put(self, ref, value, *, expected_version):
        if getattr(ref, "scope", "") != "application":
            self.version += 1
            self.state = deepcopy(value)
        return NS(is_set=True)

    async def call(self, name, **kw):
        return await tools.invoke(self.host, self.ops, name, kw)


class ScientificMemory(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeHost(base_state())
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}).start()
        patch.object(source_claims, "uploads", AsyncMock(return_value={})).start()

    async def test_declare_evidence_is_idempotent_and_validates_source(self):
        args = dict(content="Paper A reports 42% response.",
                    source_paper_link="10.1/a", locator="abstract",
                    evidence_type="quote")
        first = await self.fake.call("declare_evidence", **args)
        self.assertEqual(first["status"], "ok")
        again = await self.fake.call("declare_evidence", **args)
        self.assertEqual(again["evidence_id"], first["evidence_id"])
        self.assertEqual(len(self.fake.state["memory_evidence"]), 1)
        self.assertIn("error", await self.fake.call(
            "declare_evidence", content="x", source_paper_link="10.9/missing"))
        self.assertIn("error", await self.fake.call(
            "declare_evidence", content="", source_paper_link="10.1/a"))

    async def test_claim_with_evidence_alias_returns_chip_map_and_guards(self):
        ev = await self.fake.call(
            "declare_evidence", content="Paper A reports 42% response.",
            source_paper_link="10.1/a")
        result = await self.fake.call(
            "declare_claim", content="Response rate was 42%.",
            claim_type="computed", confidence="high", locator="report",
            cites_evidence_aliases={"evidence1": ev["evidence_id"]})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["chip_map"]["evidence1"]["kind"], "evidence")
        self.assertEqual(result["chip_map"]["evidence1"]["id"], ev["evidence_id"])
        self.assertEqual(len(self.fake.state["memory_claims"]), 1)
        self.assertIn("error", await self.fake.call(
            "declare_claim", content="no citation"))
        self.assertIn("error", await self.fake.call(
            "declare_claim", content="x",
            cites_evidence_aliases={"evidence9": "ev-missing"}))
        self.assertIn("error", await self.fake.call(
            "declare_claim", content="x",
            cites_dbrecord_aliases={"dbrecord1": "uniprot:P38398"}))

    async def test_delete_one_memory_keeps_the_other_and_report_readable(self):
        a = await self.fake.call(
            "declare_evidence", content="UNIQUE_MARKER_A 42%",
            source_paper_link="10.1/a")
        b = await self.fake.call(
            "declare_evidence", content="UNIQUE_MARKER_B 17%",
            source_paper_link="10.1/b")
        hits = await self.fake.call("query_graph", query="UNIQUE_MARKER_A")
        self.assertTrue(any(h["id"] == a["evidence_id"] for h in hits["hits"]))
        # Freeze a report version that references A; deleting memory never edits it.
        version = dict(id=1, branch=0, stage="report", turn="old",
                       time="2026-12-20T00:00:00+00:00", text="report [evidence1]",
                       sha=lab.digest("report [evidence1]"), sources=[], citations=[],
                       path=["Q"], memory_chip_map={"evidence1": {
                           "kind": "evidence", "id": a["evidence_id"],
                           "label": "evidence1", "text": "UNIQUE_MARKER_A 42%"}})
        self.fake.state["versions"].append(version)
        self.fake.version += 1
        deleted = await self.fake.call(
            "delete_memory", node_type="evidence", node_id=a["evidence_id"])
        self.assertEqual(deleted["status"], "ok")
        hits = await self.fake.call("query_graph", query="UNIQUE_MARKER_A")
        self.assertFalse(any(h["id"] == a["evidence_id"] for h in hits["hits"]))
        hits = await self.fake.call("query_graph", query="UNIQUE_MARKER_B")
        self.assertTrue(any(h["id"] == b["evidence_id"] for h in hits["hits"]))
        frozen = self.fake.state["versions"][0]
        ref, = report_refs.reader(self.fake.state, frozen)["references"]
        self.assertEqual(ref["text"], "UNIQUE_MARKER_A 42%")
        self.assertIn("error", await self.fake.call(
            "delete_memory", node_type="evidence", node_id="ev-missing"))

    async def test_disabled_memory_refuses_new_evidence_but_keeps_old(self):
        old = await self.fake.call(
            "declare_evidence", content="old evidence 42%",
            source_paper_link="10.1/a")
        self.fake.disabled = True
        refused = await self.fake.call(
            "declare_evidence", content="new evidence 17%",
            source_paper_link="10.1/b")
        self.assertEqual(refused["error"], "graph_disabled")
        self.assertEqual([e["id"] for e in self.fake.state["memory_evidence"]],
                         [old["evidence_id"]])
        graph = memory.project(memory.snapshot(self.fake.state))
        self.assertTrue(any(n["key"] == old["evidence_id"] for n in graph["nodes"]))

    async def test_trace_provenance_walks_to_goal_and_reports_broken_or_truncated(self):
        state = self.fake.state
        lab.save(state, "turn-1", "source result")
        self.fake.state = state
        self.fake.version += 1
        ev = await self.fake.call(
            "declare_evidence", content="Paper A reports 42% response.",
            source_paper_link="10.1/a")
        claim = await self.fake.call(
            "declare_claim", content="Response rate was 42%.",
            cites_evidence_aliases={"evidence1": ev["evidence_id"]})
        state = self.fake.state
        # Link the claim to a report version produced in the same request.
        science_memory.attach_report(state, "req-1", state["versions"][-1])
        self.fake.state = state
        self.fake.version += 1
        result = await self.fake.call(
            "trace_provenance", node_id=claim["claim_id"])
        self.assertFalse(result["broken"])
        self.assertFalse(result["truncated"])
        self.assertTrue(result["chain"])
        self.assertEqual(result["chain"][0]["id"], claim["claim_id"])
        self.assertTrue(result["chain"][-1]["is_terminal"])
        short = await self.fake.call(
            "trace_provenance", node_id=claim["claim_id"], max_hops=1)
        self.assertTrue(short["truncated"])
        unknown = await self.fake.call(
            "trace_provenance", node_id="missing-node")
        self.assertIn("error", unknown)
        # A claim that is never attached to any report/result is broken.
        state = self.fake.state
        state["memory_claims"].append(dict(
            id="claim-orphan", text="orphan", cites={}, chip_map={},
            request_id="other"))
        self.fake.state = state
        self.fake.version += 1
        orphan = await self.fake.call(
            "trace_provenance", node_id="claim-orphan")
        self.assertTrue(orphan["broken"])
        self.assertTrue(orphan["reason"])

    async def test_declare_claim_evidence_attaches_chip_to_report_artifact(self):
        ev = await self.fake.call(
            "declare_evidence", content="Paper A reports 42% response.",
            source_paper_link="10.1/a")
        claim = await self.fake.call(
            "declare_claim", content="Response rate was 42%.",
            cites_evidence_aliases={"evidence1": ev["evidence_id"]})
        text = "Response rate was 42% [evidence1].\n"
        self.fake.ops.session.read_file.return_value = {
            "status": "ready",
            "file": {"content": text, "mimeType": "text/markdown"},
        }
        receipt = await tools.invoke(
            self.fake.host, self.fake.ops, "declare_artifact",
            {"path": "reports/report.md"})
        self.assertNotIn("error", receipt)
        state = self.fake.state
        version = state["versions"][-1]
        self.assertIn("evidence1", version["memory_chip_map"])
        claims = [c for c in state["memory_claims"] if c["id"] == claim["claim_id"]]
        self.assertEqual(claims[0]["report_version"], version["id"])
        refs = report_refs.reader(state, version)["references"]
        self.assertEqual([(r["kind"], r["label"], r["id"]) for r in refs],
                         [("evidence", "evidence1", ev["evidence_id"])])
        trace = await self.fake.call("trace_provenance", node_id=claim["claim_id"])
        self.assertFalse(trace["broken"])


class EvolveGraphAndChain(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeHost(base_state())
        patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}).start()
        patch.object(source_claims, "uploads", AsyncMock(return_value={})).start()
        self.addCleanup(patch.stopall)

    def evolve_job(self, job_id="job-1"):
        return dict(
            id=job_id, method="puct", metric="loss", direction="minimize",
            objective="优化示例任务", scorecard="card-sha", winner=1,
            calls=3, provider="model", searchStatus="succeeded",
            nodes=[
                dict(index=0, text="baseline", sha="a" * 64, score=0.5, probeValue=0.5),
                dict(index=1, text="candidate", sha="b" * 64, score=0.2, gateValue=0.2, parent=0),
                dict(index=2, text="other", sha="c" * 64, score=0.3, gateValue=0.3, parent=0),
            ],
        )

    async def test_evolve_experiments_project_search_and_candidates_into_graph(self):
        state = self.fake.state
        state["experiments"] = [self.evolve_job()]
        self.fake.state = state; self.fake.version += 1
        graph = memory.project(memory.snapshot(state))
        nodes = {n["key"]: n for n in graph["nodes"]}
        self.assertIn("es-job-1", nodes)
        self.assertEqual(nodes["es-job-1"]["kind"], "搜索")
        self.assertIn("loss · 2 候选 · 优选 #1", nodes["es-job-1"]["title"])
        self.assertEqual(nodes["es-job-1-0"]["kind"], "演化")
        self.assertIn("loss 0.5", nodes["es-job-1-0"]["title"])
        self.assertIn("优选", nodes["es-job-1-1"]["title"])
        self.assertIn("变异", nodes["es-job-1-2"]["detail"])
        edges = [tuple(e) for e in graph["edges"]]
        self.assertIn(("es-job-1", "es-job-1-0", "候选"), edges)
        self.assertIn(("es-job-1", "es-job-1-1", "优选"), edges)
        self.assertIn(("es-job-1-0", "es-job-1-2", "变异"), edges)

    async def test_job_already_projected_via_version_is_not_duplicated(self):
        state = self.fake.state
        job = self.evolve_job("job-v")
        state["experiments"] = [job]
        state["versions"] = [dict(
            id=1, branch=0, stage="evolve", file=None, turn="t1", time="2026-12-20T00:00:00+00:00",
            text="winner", sha=lab.digest("winner"), sources=[], citations=[], path=["Q"],
            judgment=job, tools=[dict(name="mcp_sdresearch_evolve_run", id="job-v", sha="card-sha")],
        )]
        self.fake.state = state; self.fake.version += 1
        graph = memory.project(memory.snapshot(state))
        keys = {n["key"] for n in graph["nodes"]}
        self.assertIn("jjob-v1", keys)
        self.assertNotIn("es-job-v", keys)

    async def test_get_chain_and_chain_exists_walk_supports_and_artifact(self):
        state = self.fake.state
        ev = await self.fake.call(
            "declare_evidence", content="Paper A reports 42% response.",
            source_paper_link="10.1/a")
        claim = await self.fake.call(
            "declare_claim", content="Response rate was 42%.",
            cites_evidence_aliases={"evidence1": ev["evidence_id"]})
        state = self.fake.state
        science_memory.attach_report(state, "req-1", state["versions"][-1] if state["versions"] else self.version())
        # ensure a report version exists for stated_in
        if not state["versions"]:
            state["versions"].append(self.version())
            science_memory.attach_report(state, "req-1", state["versions"][-1])
        self.fake.state = state; self.fake.version += 1
        chain = await self.fake.call(
            "get_chain", node_id=claim["claim_id"], kind="supports")
        self.assertIn(ev["evidence_id"], [n["id"] for n in chain["nodes"]])
        self.assertEqual(chain["kind"], "supports")
        self.assertFalse(chain["broken"])
        exists = await self.fake.call(
            "chain_exists", node_id=claim["claim_id"], kinds=["supports", "artifact"])
        self.assertTrue(exists["chains"]["supports"])
        self.assertIn("artifact", exists["chains"])
        upstream = await self.fake.call(
            "get_chain", node_id=claim["claim_id"], kind="upstream")
        self.assertFalse(upstream["broken"])
        self.assertTrue(upstream["chain"])
        missing = await self.fake.call("get_chain", node_id="missing-node")
        self.assertIn("error", missing)

    def version(self):
        text = "report [evidence1]"
        return dict(id=1, branch=0, stage="report", file=None, turn="t1",
                    time="2026-12-20T00:00:00+00:00", text=text,
                    sha=lab.digest(text), sources=[], citations=[], path=["Q"])

    def test_memory_records_card_exposes_deleted_state_and_delete_actions(self):
        state = dict(
            memory_evidence=[dict(id="ev-1", text="marker A")],
            memory_claims=[dict(id="claim-1", text="claim A")],
        )
        rendered = str(extension.memory_records_card(state))
        self.assertIn("memory_delete_evidence_ev-1", rendered)
        self.assertIn("memory_delete_claim_claim-1", rendered)
        self.assertIn("证据 1 · 主张 1", rendered)
