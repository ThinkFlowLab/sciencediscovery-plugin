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


class SDButtonChainContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeHost(base_state())
        patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}).start()
        patch.object(source_claims, "uploads", AsyncMock(return_value={})).start()
        self.addCleanup(patch.stopall)

    async def _claim_with_evidence(self, attach=True):
        ev = await self.fake.call("declare_evidence", content="Paper A reports 42%.",
                                  source_paper_link="10.1/a")
        claim = await self.fake.call(
            "declare_claim", content="Rate was 42%.",
            cites_evidence_aliases={"evidence1": ev["evidence_id"]})
        state = self.fake.state
        lab.save(state, "turn-1", "source result")
        if attach:
            science_memory.attach_report(state, "req-1", state["versions"][-1])
        self.fake.state = state
        self.fake.version += 1
        return ev, claim

    async def test_sd_button_chain_is_strict_and_all_or_nothing(self):
        ev, claim = await self._claim_with_evidence(attach=False)
        # Evidence -> Claim exists, but the terminal stated_in hop does not:
        # SD's all-or-nothing walk must return an empty chain.
        broken = await self.fake.call(
            "get_chain", node_id=ev["evidence_id"],
            kind="viewCitingArtifactForEvidence")
        self.assertEqual(broken["nodes"], [])
        self.assertTrue(broken["broken"])
        exists = await self.fake.call(
            "chain_exists", node_id=ev["evidence_id"],
            kinds=["viewCitingClaimForEvidence",
                   "viewCitingArtifactForEvidence"])
        self.assertTrue(exists["chains"]["viewCitingClaimForEvidence"])
        self.assertFalse(exists["chains"]["viewCitingArtifactForEvidence"])
        # strict Evidence filter for a Claim
        citing = await self.fake.call(
            "get_chain", node_id=claim["claim_id"],
            kind="viewCitingEvidenceForClaim")
        self.assertEqual({n["id"] for n in citing["nodes"]},
                         {claim["claim_id"], ev["evidence_id"]})
        evidence_node = next(n for n in citing["nodes"] if n["id"] == ev["evidence_id"])
        self.assertEqual(evidence_node["label"], "Evidence")
        self.assertEqual(citing["total"], 2)

    async def test_sd_button_chain_matches_get_chain_and_chain_exists(self):
        ev, claim = await self._claim_with_evidence(attach=True)
        chain = await self.fake.call(
            "get_chain", node_id=ev["evidence_id"],
            kind="viewCitingArtifactForEvidence")
        self.assertEqual({n["label"] for n in chain["nodes"]},
                         {"Evidence", "Claim", "Artifact"})
        self.assertTrue(chain["edges"])
        exists = await self.fake.call(
            "chain_exists", node_id=ev["evidence_id"],
            kinds=["viewCitingArtifactForEvidence"])
        self.assertTrue(exists["chains"]["viewCitingArtifactForEvidence"])
        # composite Artifact id and version-N resolution
        artifact = next(n for n in chain["nodes"] if n["label"] == "Artifact")
        by_version = await self.fake.call(
            "get_chain", node_id="version-" + artifact["id"].lstrip("v"),
            kind="viewContainedClaims")
        self.assertTrue(by_version["nodes"])
        unknown = await self.fake.call(
            "get_chain", node_id=claim["claim_id"], kind="viewNope")
        self.assertEqual(unknown.get("code"), "bad_request")



class SDDesktopEvidenceCardContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        state = base_state()
        state["branches"][0]["citations"]["10.1/a · Paper A"].update(
            abstract="<h4>Results</h4><p>Paper A reports 42% response.</p>",
        )
        self.fake = FakeHost(state)
        patch.dict(os.environ, {"SD_DISABLE_RECOVERY": "1"}).start()
        patch.object(source_claims, "uploads", AsyncMock(return_value={})).start()
        self.addCleanup(patch.stopall)

    async def test_paper_evidence_freezes_desktop_card_fields_on_report(self):
        ev = await self.fake.call(
            "declare_evidence", content="Paper A reports 42% response.",
            source_paper_link="10.1/a", locator="abstract",
            evidence_type="quote")
        claim = await self.fake.call(
            "declare_claim", content="Rate was 42%.",
            cites_evidence_aliases={"evidence1": ev["evidence_id"]})
        state = self.fake.state
        lab.save(state, "turn-card", "Report [evidence1]")
        science_memory.attach_report(state, "req-1", state["versions"][-1])
        self.fake.state = state
        from package.plugins.research import report_refs
        refs = report_refs.reader(state, state["versions"][-1])["references"]
        ref = next(x for x in refs if x["label"] == "evidence1")
        self.assertEqual(ref["kind"], "evidence")
        self.assertEqual(ref["locator"], "abstract")
        self.assertEqual(ref["evidence_type"], "quote")
        self.assertIn("Paper A reports 42%", ref["paper"]["abstract"])
        self.assertEqual(ref["source_kind"], "paper")
        self.assertEqual(ref["source_label"], "10.1/a · Paper A")
        self.assertIn("created_at", ref)
        self.assertEqual(claim["chip_map"]["evidence1"]["id"], ev["evidence_id"])
