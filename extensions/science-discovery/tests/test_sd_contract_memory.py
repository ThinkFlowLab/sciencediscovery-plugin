"""Contract tests derived from SD services/memory-graph/tests/*.

These assert the SD-visible contracts (error codes, trace response shape/reason
strings, source/media gates) against the plugin's tool layer. They do not claim
the plugin runs the sidecar service; graph storage/event mirroring remains a
separate parity gap documented in design/memory_parity.md.
"""
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[1]))
from package.plugins.research import extension, lab, science_memory, source_claims
from tests.test_science_memory import FakeHost, base_state


class SDTraceContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeHost(base_state())
        patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}).start()
        patch.object(source_claims, "uploads", AsyncMock(return_value={})).start()
        self.addCleanup(patch.stopall)

    async def make_claim(self):
        ev = await self.fake.call("declare_evidence", content="Paper A reports 42%.",
                                  source_paper_link="10.1/a")
        claim = await self.fake.call("declare_claim", content="Rate was 42%.",
                                     cites_evidence_aliases={"evidence1": ev["evidence_id"]})
        state = self.fake.state
        lab.save(state, "turn-1", "source result")
        science_memory.attach_report(state, "req-1", state["versions"][-1])
        self.fake.state = state
        self.fake.version += 1
        return claim

    async def test_a_trace_reaches_the_research_goal(self):
        claim = await self.make_claim()
        body = await self.fake.call("trace_provenance", node_id=claim["claim_id"])
        self.assertFalse(body["broken"])
        self.assertFalse(body["truncated"])
        self.assertIn("reached terminal node ResearchGoal", body["reason"])
        self.assertTrue(body["chain"][-1]["is_terminal"])
        self.assertEqual(body["chain"][-1]["node"]["label"], "ResearchGoal")

    async def test_a_trace_is_truncated_at_the_hop_limit(self):
        claim = await self.make_claim()
        body = await self.fake.call("trace_provenance", node_id=claim["claim_id"], max_hops=1)
        self.assertFalse(body["broken"])
        self.assertTrue(body["truncated"])
        self.assertIn("truncated at max_hops=1", body["reason"])

    async def test_an_unknown_start_node_is_not_found(self):
        body = await self.fake.call("trace_provenance", node_id="no-such-node")
        self.assertEqual(body.get("code"), "not_found")

    async def test_invalid_bounds_are_rejected(self):
        for kw in (dict(node_id=" "), dict(node_id="art", max_hops=0),
                   dict(node_id="art", max_hops=33),
                   dict(node_id="art", target_label="Nope")):
            body = await self.fake.call("trace_provenance", **kw)
            self.assertEqual(body.get("code"), "bad_request")


class SDDeclareContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeHost(base_state())
        patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}).start()
        patch.object(source_claims, "uploads", AsyncMock(return_value={
            "f-csv": "/assets/data.csv", "f-pdf": "/assets/paper.pdf"})).start()
        self.addCleanup(patch.stopall)

    async def test_evidence_source_validation_matches_sd_error_codes(self):
        none = await self.fake.call("declare_evidence", content="x")
        self.assertEqual(none["error"], "no_source")
        both = await self.fake.call("declare_evidence", content="x",
                                    source_paper_link="10.1/a", source_file_id="f-pdf")
        self.assertEqual(both["error"], "ambiguous_source")
        bad_paper = await self.fake.call("declare_evidence", content="x",
                                         source_paper_link="10.9/missing")
        self.assertEqual(bad_paper["error"], "source_paper_not_found")
        csv = await self.fake.call("declare_evidence", content="x", source_file_id="f-csv")
        self.assertEqual(csv["error"], "source_file_not_pdf")
        pdf = await self.fake.call("declare_evidence", content="x", source_file_id="f-pdf")
        self.assertEqual(pdf["status"], "ok")
        web = await self.fake.call("declare_evidence", content="x",
                                   source_webpage_link="https://example.org/page")
        self.assertEqual(web["error"], "source_webpage_not_found")

    async def test_claim_cite_guard_matches_sd_error_codes(self):
        no_cites = await self.fake.call("declare_claim", content="claim")
        self.assertEqual(no_cites["error"], "no_cites_target")
        missing_ev = await self.fake.call(
            "declare_claim", content="claim",
            cites_evidence_aliases={"evidence1": "ev-missing"})
        self.assertEqual(missing_ev["error"], "evidence_not_found")
        missing_art = await self.fake.call(
            "declare_claim", content="claim",
            cites_artifact_aliases={"artifact1": "version-999"})
        self.assertEqual(missing_art["error"], "artifact_version_not_found")
        db = await self.fake.call(
            "declare_claim", content="claim",
            cites_dbrecord_aliases={"dbrecord1": "uniprot:P38398"})
        self.assertEqual(db["error"], "db_record_not_found")
