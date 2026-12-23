"""sdsources tool arguments follow the original source manifests."""
import unittest
from unittest.mock import AsyncMock, patch

from package.plugins.research import sources_server
from package.plugins.research.literature import tool_contract
from research.literature import public_biomed_mcp


async def tool_names():
    return {t.name.replace("-", "_") for t in await sources_server.SERVER.list_tools()}


class ContractCoverage(unittest.IsolatedAsyncioTestCase):
    async def test_every_sdsources_tool_has_contract(self):
        names = await tool_names()
        self.assertEqual(len(names), 40)
        self.assertEqual(set(tool_contract.SCHEMAS), names)
        for name, schema in tool_contract.SCHEMAS.items():
            self.assertEqual(schema.get("additionalProperties"), False, name)
            self.assertIsInstance(schema.get("properties"), dict, name)

    async def test_original_schema_metadata_is_preserved(self):
        self.assertEqual(set(tool_contract.SCHEMAS["arxiv_search"]["properties"]),
                         {"query", "limit", "offset", "from_date", "to_date"})
        self.assertEqual(set(tool_contract.SCHEMAS["uniprot_search"]["properties"]),
                         {"query", "limit"})
        self.assertEqual(set(tool_contract.SCHEMAS["wiki_get_pages"]["properties"]),
                         {"paths", "max_tokens"})
        self.assertEqual(tool_contract.SCHEMAS["pdb_prepare_structure_download"]["properties"]["format"]["enum"],
                         ["cif", "pdb"])
        self.assertEqual(tool_contract.SCHEMAS["pubmed_prepare_paper_download"]["properties"]["identifier"]["pattern"],
                         r"^\d{1,9}$")


class ValidationRejects(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_argument_is_rejected_for_every_tool(self):
        for name in tool_contract.SCHEMAS:
            issues = tool_contract.validate_arguments(name, {"__unexpected__": 1})
            self.assertTrue(any("__unexpected__" in x and "not allowed" in x for x in issues),
                            (name, issues))
            self.assertTrue(tool_contract.validate_arguments(name, ["not", "object"]), name)

    async def test_limit_and_numeric_bounds_are_enforced(self):
        bad = [
            ("arxiv_search", dict(query="x", limit=0)),
            ("arxiv_search", dict(query="x", limit=26)),
            ("arxiv_search", dict(query="x", limit=True)),
            ("arxiv_search", dict(query="x", limit=1.5)),
            ("arxiv_search", dict(query="x", offset=-1)),
            ("arxiv_search", dict(query="x", offset=10001)),
            ("biorxiv_search_preprints", dict(query="x", days=0)),
            ("biorxiv_search_preprints", dict(query="x", days=366)),
            ("biorxiv_prepare_paper_download", dict(doi="10.1101/2020.01.01.1", version=0)),
            ("biorxiv_prepare_paper_download", dict(doi="10.1101/2020.01.01.1", version=101)),
            ("chembl_similarity_search", dict(smiles="CCO", similarity=39)),
            ("chembl_similarity_search", dict(smiles="CCO", similarity=101)),
            ("uniprot_search", dict(query="x", limit=26)),
            ("wiki_search", dict(query="x", limit=26)),
            ("wiki_get_pages", dict(paths=["a"], max_tokens=99)),
            ("wiki_get_pages", dict(paths=["a"], max_tokens=16001)),
        ]
        for name, args in bad:
            self.assertTrue(tool_contract.validate_arguments(name, args), (name, args))
        good = [
            ("arxiv_search", dict(query="x", limit=25, offset=10000)),
            ("biorxiv_search_preprints", dict(query="x", days=365)),
            ("chembl_similarity_search", dict(smiles="CCO", similarity=40)),
            ("wiki_get_pages", dict(paths=["a"], max_tokens=100)),
        ]
        for name, args in good:
            self.assertEqual(tool_contract.validate_arguments(name, args), [], (name, args))

    async def test_required_fields_and_empty_values_are_rejected(self):
        for name in ("arxiv_search", "pubmed_search", "europe_pmc_search",
                     "pdb_lookup_structure", "uniprot_lookup", "wiki_get_page"):
            self.assertTrue(tool_contract.validate_arguments(name, {}), name)
        cases = [
            ("pubmed_search", dict(query="")),
            ("arxiv_search", dict(query="x" * 501)),
            ("arxiv_search", dict(query="x", from_date="20200101")),
            ("uniprot_search", dict(query="   ")),
            ("uniprot_search", dict(query="x" * 501)),
            ("geolist_files", dict(accession="GSE")),
            ("geo_list_files", dict(accession="bad")),
            ("reactome_enrichment", dict(identifiers=[])),
            ("reactome_enrichment", dict(identifiers=["G"] * 501)),
            ("wiki_search", dict(query="")),
            ("wiki_search", dict(query="x" * 501)),
            ("wiki_get_pages", dict(paths=[])),
            ("wiki_get_pages", dict(paths=["a"] * 21)),
            ("wiki_get_page", dict(path="x" * 501)),
        ]
        for name, args in cases:
            self.assertTrue(tool_contract.validate_arguments(name, args), (name, args))

    async def test_patterns_and_enums_are_enforced(self):
        cases = [
            ("arxiv_get_paper", dict(identifier="../etc")),
            ("arxiv_prepare_paper_download", dict(identifier="not-an-id")),
            ("pubmed_prepare_paper_download", dict(identifier="PMC123")),
            ("europe_pmc_prepare_paper_download", dict(identifier="12345")),
            ("biorxiv_lookup_doi", dict(doi="10.9999/abc")),
            ("medrxiv_lookup_doi", dict(doi="10.9999/ok")),
            ("pdb_prepare_structure_download", dict(pdb_id="1abc", format="xml")),
            ("pdb_lookup_structure", dict(pdb_id="12345")),
            ("ensembl_lookup_gene", dict(id="bad id")),
            ("ensembl_lookup_transcript", dict(id="ENSG000001")),
            ("ensembl_overlap_region", dict(region="1:1-10", feature="bad")),
            ("reactome_lookup_pathway", dict(id="not-a-pathway")),
            ("geo_lookup_accession", dict(accession="bad")),
            ("geo_prepare_dataset_download", dict(accession="GSE123", format="bad")),
            ("geo_prepare_dataset_download", dict(accession="GDS123")),
            ("uniprot_lookup", dict(accession="bad")),
            ("uniprot_prepare_sequence", dict(accession="P38398", format="xml")),
        ]
        for name, args in cases:
            self.assertTrue(tool_contract.validate_arguments(name, args), (name, args))
        self.assertEqual(tool_contract.validate_arguments("biorxiv_lookup_doi", dict(doi="10.1101/2020.01.01.1")), [])
        self.assertEqual(tool_contract.validate_arguments("medrxiv_lookup_doi", dict(doi="10.64898/2026.01.01.1")), [])
        self.assertEqual(tool_contract.validate_arguments("arxiv_get_paper", dict(identifier="1706.03762v2")), [])
        self.assertEqual(tool_contract.validate_arguments("ensembl_lookup_gene", dict(id="ENSG00000141510.5")), [])

    async def test_uniprot_and_wiki_constraints_are_enforced(self):
        self.assertTrue(tool_contract.validate_arguments("uniprot_lookup", dict(accession="P123")))
        self.assertEqual(tool_contract.validate_arguments("uniprot_lookup", dict(accession="P12345")), [])
        self.assertTrue(tool_contract.validate_arguments("wiki_get_page", dict(path="a/b", extra=1)))
        self.assertEqual(tool_contract.validate_arguments("wiki_get_page", dict(path="a/b")), [])


class ServerBoundary(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_call_returns_structured_error_without_network(self):
        with patch.object(public_biomed_mcp, "_get_json", AsyncMock()) as get_json:
            result = await sources_server.SERVER.call_tool(
                "arxiv_search", {"query": "x", "limit": 100}
            )
            self.assertTrue(get_json.await_count == 0)
        self.assertTrue(result.isError)
        body = result.structuredContent
        self.assertEqual(body["kind"], "invalid_input")
        self.assertFalse(body["ok"])
        self.assertTrue(any("limit" in x and "too large" in x for x in body["issues"]))
        self.assertIn("Invalid input", result.content[0].text)

    async def test_valid_arguments_reach_tool_without_contract_error(self):
        with patch.object(public_biomed_mcp, "_pdb_entry", AsyncMock(return_value={})):
            result = await sources_server.SERVER.call_tool(
                "pdb_prepare_structure_download", {"pdb_id": "1abc", "format": "cif"}
            )
        self.assertFalse(getattr(result, "isError", False))
        text = str(result)
        self.assertIn("pdb:1ABC:cif", text)


if __name__ == "__main__":
    unittest.main()
