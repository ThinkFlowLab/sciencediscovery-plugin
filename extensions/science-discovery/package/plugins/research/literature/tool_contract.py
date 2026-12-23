"""Strict input contracts for the 40 tools of the merged sdsources MCP.

The original ScienceDiscovery source manifests (packages/mcp-sources/src/*.ts)
declare each tool's inputSchema with additionalProperties=false and explicit
limits/patterns/enums; its broker validated arguments before calling the MCP
server. The plugin merges those provider servers into one stdio service, so
this module restores the same boundary validation without changing the
exported inputSchema fingerprints used to match host-provided source tools.
"""

from __future__ import annotations

import re
from typing import Any


def _string(**extra: Any) -> dict[str, Any]:
    return {"type": "string", **extra}


def _integer(**extra: Any) -> dict[str, Any]:
    return {"type": "integer", **extra}


def _enum(values: list[str], default: str | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "string", "enum": values}
    if default is not None:
        schema["default"] = default
    return schema


def _schema(properties: dict[str, dict[str, Any]], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required or [],
            "additionalProperties": False}


_TEXT = _string(minLength=1, maxLength=500)
_LIMIT = _integer(default=5, minimum=1, maximum=25)
_ISO_DATE = _string(minLength=10, maxLength=10, pattern=r"^\d{4}-\d{2}-\d{2}$")
_DATE_PROPS = {"from_date": _ISO_DATE, "to_date": _ISO_DATE}
_ARXIV_ID = (r"^(?:\d{4}\.\d{4,5}|[A-Za-z.-]+/\d{7})(?:v\d+)?$")
_PREPRINT_DOI = r"^(?:10\.1101|10\.64898)/.+$"
_PDB_ID = r"^[A-Za-z0-9]{4}$"
_UNIPROT_ACCESSION = r"^[A-Za-z0-9][A-Za-z0-9-]+$"


def _preprint_tools() -> dict[str, dict[str, Any]]:
    doi = _string(minLength=1, maxLength=80, pattern=_PREPRINT_DOI)
    return {
        "lookup_doi": _schema({"doi": doi}, ["doi"]),
        "prepare_paper_download": _schema(
            {"doi": doi, "version": _integer(minimum=1, maximum=100)}, ["doi"]),
        "search_preprints": _schema(
            {"query": _TEXT, "days": _integer(default=30, minimum=1, maximum=365),
             "limit": _LIMIT, "category": _string(minLength=1, maxLength=100)},
            ["query"]),
    }


def _biomed_schemas() -> dict[str, dict[str, Any]]:
    s: dict[str, dict[str, Any]] = {}
    s["arxiv_search"] = _schema(
        {"query": _TEXT, "limit": _LIMIT,
         "offset": _integer(default=0, minimum=0, maximum=10_000), **_DATE_PROPS}, ["query"])
    s["arxiv_get_paper"] = _schema(
        {"identifier": _string(minLength=1, maxLength=80, pattern=_ARXIV_ID)}, ["identifier"])
    s["arxiv_prepare_paper_download"] = _schema(
        {"identifier": _string(minLength=1, maxLength=80, pattern=_ARXIV_ID)}, ["identifier"])
    s["pubmed_search"] = _schema({"query": _TEXT, "limit": _LIMIT, **_DATE_PROPS}, ["query"])
    s["pubmed_prepare_paper_download"] = _schema(
        {"identifier": _string(minLength=1, maxLength=80, pattern=r"^\d{1,9}$")}, ["identifier"])
    s["europe_pmc_search"] = _schema({"query": _TEXT, "limit": _LIMIT, **_DATE_PROPS}, ["query"])
    s["europe_pmc_prepare_paper_download"] = _schema(
        {"identifier": _string(minLength=1, maxLength=80, pattern=r"^PMC\d{1,12}$")}, ["identifier"])
    for server in ("biorxiv", "medrxiv"):
        for tool, schema in _preprint_tools().items():
            s[f"{server}_{tool}"] = schema
    s["pdb_search_structures"] = _schema({"query": _TEXT, "limit": _LIMIT}, ["query"])
    s["pdb_lookup_structure"] = _schema(
        {"pdb_id": _string(minLength=1, maxLength=80, pattern=_PDB_ID)}, ["pdb_id"])
    s["pdb_prepare_structure_download"] = _schema(
        {"pdb_id": _string(minLength=1, maxLength=80, pattern=_PDB_ID),
         "format": _enum(["cif", "pdb"], "cif")}, ["pdb_id"])
    s["ensembl_lookup_gene"] = _schema(
        {"id": _string(minLength=1, maxLength=80, pattern=r"^ENS[A-Z]*G\d+(?:\.\d+)?$"),
         "species": _string(default="human")}, ["id"])
    s["ensembl_lookup_transcript"] = _schema(
        {"id": _string(minLength=1, maxLength=80, pattern=r"^ENS[A-Z]*T\d+(?:\.\d+)?$"),
         "species": _string(default="human")}, ["id"])
    s["ensembl_overlap_region"] = _schema(
        {"region": _string(minLength=1, maxLength=100),
         "species": _string(default="human"),
         "feature": _enum(["gene", "transcript", "variation"], "gene")}, ["region"])
    s["ensembl_variant_consequence"] = _schema(
        {"id": _string(minLength=1, maxLength=100), "species": _string(default="human")}, ["id"])
    s["reactome_search_pathways"] = _schema(
        {"query": _TEXT, "limit": _LIMIT, "species": _string(default="Homo sapiens")}, ["query"])
    s["reactome_lookup_pathway"] = _schema(
        {"id": _string(minLength=1, maxLength=80, pattern=r"^R-[A-Z]{3}-\d+$")}, ["id"])
    s["reactome_enrichment"] = _schema(
        {"identifiers": {"type": "array", "minItems": 1, "maxItems": 500,
                         "items": _string(minLength=1, maxLength=100)},
         "species": _string(default="Homo sapiens")}, ["identifiers"])
    s["clinvar_search_variants"] = _schema({"query": _TEXT, "limit": _LIMIT}, ["query"])
    s["clinvar_lookup_accession"] = _schema({"accession": _string(minLength=1, maxLength=100)}, ["accession"])
    s["clinvar_get_assertions"] = _schema({"accession": _string(minLength=1, maxLength=100)}, ["accession"])
    s["chembl_search_activities"] = _schema(
        {"limit": _LIMIT, "molecule_chembl_id": _string(minLength=1, maxLength=50),
         "target_chembl_id": _string(minLength=1, maxLength=50)})
    s["chembl_search_molecules"] = _schema({"query": _TEXT, "limit": _LIMIT}, ["query"])
    s["chembl_search_targets"] = _schema({"query": _TEXT, "limit": _LIMIT}, ["query"])
    s["chembl_similarity_search"] = _schema(
        {"smiles": _string(minLength=1, maxLength=2_000),
         "similarity": _integer(default=70, minimum=40, maximum=100),
         "limit": _LIMIT}, ["smiles"])
    s["geo_search_studies"] = _schema({"query": _TEXT, "limit": _LIMIT}, ["query"])
    s["geo_lookup_accession"] = _schema(
        {"accession": _string(minLength=1, maxLength=80, pattern=r"^(GSE|GDS|GPL|GSM)\d+$")},
        ["accession"])
    s["geo_list_files"] = _schema(
        {"accession": _string(minLength=1, maxLength=80, pattern=r"^GSE\d+$")}, ["accession"])
    s["geo_prepare_dataset_download"] = _schema(
        {"accession": _string(minLength=1, maxLength=80, pattern=r"^GSE\d+$"),
         "format": _enum(["series-matrix", "soft"], "series-matrix")}, ["accession"])
    return s


def _other_schemas() -> dict[str, dict[str, Any]]:
    s: dict[str, dict[str, Any]] = {}
    s["uniprot_search"] = _schema(
        {"query": {**_TEXT, "trimNonEmpty": True}, "limit": _LIMIT}, ["query"])
    s["uniprot_lookup"] = _schema(
        {"accession": _string(minLength=5, maxLength=20, pattern=_UNIPROT_ACCESSION)}, ["accession"])
    s["uniprot_prepare_sequence"] = _schema(
        {"accession": _string(minLength=5, maxLength=20, pattern=_UNIPROT_ACCESSION),
         "format": _enum(["fasta", "txt"], "fasta")}, ["accession"])
    s["wiki_search"] = _schema(
        {"query": {**_TEXT, "trimNonEmpty": True}, "limit": _LIMIT}, ["query"])
    s["wiki_get_page"] = _schema({"path": _string(minLength=1, maxLength=500)}, ["path"])
    s["wiki_get_pages"] = _schema(
        {"paths": {"type": "array", "minItems": 1, "maxItems": 20,
                   "items": _string(minLength=1, maxLength=500)},
         "max_tokens": _integer(default=8000, minimum=100, maximum=16_000)}, ["paths"])
    return s


SCHEMAS: dict[str, dict[str, Any]] = {**_biomed_schemas(), **_other_schemas()}


def _type_ok(kind: str, value: Any) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return type(value) is int
    if kind == "array":
        return isinstance(value, list)
    if kind == "object":
        return isinstance(value, dict)
    return True


def validate_arguments(name: str, arguments: Any) -> list[str]:
    """Return validation issues in the original manifest's wording."""
    key = str(name).replace("-", "_")
    schema = SCHEMAS.get(key)
    if schema is None:
        return [f"tool: Unknown tool: {name}"]
    if not isinstance(arguments, dict):
        return ["input: must be an object"]
    issues: list[str] = []
    properties = schema["properties"]
    for required in schema.get("required", []):
        if required not in arguments:
            issues.append(f"{required}: is required")
    for field, value in arguments.items():
        spec = properties.get(field)
        if spec is None:
            issues.append(f"{field}: is not allowed")
            continue
        kind = spec.get("type", "string")
        if not _type_ok(kind, value):
            issues.append(f"{field}: must be a {kind}")
            continue
        if kind == "string":
            if spec.get("trimNonEmpty") and not value.strip():
                issues.append(f"{field}: must not be blank")
                continue
            minimum = spec.get("minLength")
            maximum = spec.get("maxLength")
            if minimum is not None and len(value) < minimum:
                issues.append(f"{field}: is too short")
            if maximum is not None and len(value) > maximum:
                issues.append(f"{field}: is too long")
            pattern = spec.get("pattern")
            if pattern and re.search(pattern, value, re.I) is None:
                issues.append(f"{field}: has an invalid format")
            enum = spec.get("enum")
            if enum is not None and value not in enum:
                issues.append(f"{field}: has an unsupported value")
        elif kind == "integer":
            if "minimum" in spec and value < spec["minimum"]:
                issues.append(f"{field}: is too small")
            if "maximum" in spec and value > spec["maximum"]:
                issues.append(f"{field}: is too large")
        elif kind == "array":
            if "minItems" in spec and len(value) < spec["minItems"]:
                issues.append(f"{field}: is too short")
            if "maxItems" in spec and len(value) > spec["maxItems"]:
                issues.append(f"{field}: is too long")
            item_spec = spec.get("items") or {}
            for index, item in enumerate(value):
                if not _type_ok(item_spec.get("type", "string"), item):
                    issues.append(f"{field}[{index}]: must be a {item_spec.get('type', 'string')}")
                    continue
                if item_spec.get("pattern") and re.search(item_spec["pattern"], item, re.I) is None:
                    issues.append(f"{field}[{index}]: has an invalid format")
                if item_spec.get("minLength") is not None and len(item) < item_spec["minLength"]:
                    issues.append(f"{field}[{index}]: is too short")
                if item_spec.get("maxLength") is not None and len(item) > item_spec["maxLength"]:
                    issues.append(f"{field}[{index}]: is too long")
    return issues


def attach_tool_input_validation(server: Any) -> None:
    """Wrap FastMCP.call_tool so invalid arguments fail before any tool runs.

    Must run before attach_tool_failure_envelopes: that helper registers the
    low-level handler around the current ``server.call_tool`` attribute.
    """
    import mcp.types as types

    call_tool = server.call_tool

    async def wrapped(name: str, arguments: dict[str, Any] | None) -> Any:
        issues = validate_arguments(name, arguments)
        if issues:
            message = f"Invalid input for {name}: " + "; ".join(issues)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=message)],
                structuredContent={
                    "ok": False, "version": 1, "kind": "invalid_input",
                    "records": [], "untrusted": True, "message": message,
                    "issues": issues,
                },
                isError=True,
            )
        return await call_tool(name, arguments)

    server.call_tool = wrapped
