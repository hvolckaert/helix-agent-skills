"""Validate a local documentary evidence packet. Never calls tools or writes files.

This development check validates scope/lineage and output structure, not factual
truth, human authorization, agent behavior or deployed server enforcement.
"""

import argparse
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"list_products", "list_versions", "list_projects", "get_sync_status", "search_docs", "get_section"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_schema(schema, data):
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(data))
    if errors:
        # Do not echo sensitive instance values in validator messages.
        raise ValueError("Documentary schema validation failed")


def validate_packet(packet):
    validate_schema(read_json(ROOT / "schemas/documentary-deliverable.schema.json"), packet)
    context = packet["context"]
    project, product, version = (context[k] for k in ("project_id", "product", "version"))
    require(context["authorized_project_id"] == project, "Project authorization context mismatch")
    calls, sources = packet["calls"], packet["sources"]
    if context["source_mode"] == "supplied":
        require(not calls, "Supplied-only packets cannot claim MCP calls")
    if not context["knowledge_available"]:
        require(not calls, "Unavailable Knowledge cannot have a call trace")
    catalog = read_json(ROOT / "contracts/knowledge.tools.json")["tools"]
    responses = read_json(ROOT / "contracts/response-subsets.json")["responses"]
    rows, sections = {}, {}
    for index, call in enumerate(calls):
        tool, args, response = call["tool"], call["arguments"], call["response"]
        require(call["server"] == "knowledge" and tool in ALLOWED, "Non-documentary tool forbidden")
        validate_schema(catalog[tool]["input_schema"], args)
        validate_schema(responses[f"knowledge.{tool}"], response)
        if tool == "list_versions":
            require(args["product"] == product and response["product"] == product, "Product mismatch")
            selected = {item.get("indexed") for item in response["versions"] if item["version"] == version}
            if selected != {True}:
                require(bool(packet["limitations"]), "Missing or ambiguous version coverage needs a limitation")
        if tool == "get_sync_status":
            require(project is not None and args.get("project_id") == project, "Explicit project required for sync status")
            result_project = response.get("project")
            require(result_project is not None and result_project["project_id"] == project, "Sync status project mismatch")
            if not response["official"]["ready"] or not result_project["ready"]:
                require(bool(packet["limitations"]), "Incomplete synchronization needs a coverage limitation")
        if tool == "search_docs":
            require(args.get("product") == product and args.get("version") == version, "Explicit product/version required")
            require(type(args.get("top_k")) is int and 1 <= args["top_k"] <= 5, "Bounded search required")
            scope = args.get("source_scope")
            require(scope in {"bmc_official", "project", "all_relevant"}, "Explicit source scope required")
            if scope != "bmc_official":
                require(project is not None and args.get("project_id") == project, "Explicit authorized project required")
                require(response["context"]["project_id"] == project, "Effective project mismatch")
            else:
                require(args.get("project_id") in {None, project}, "Official request borrowed another project")
            require(response["context"]["product"] == product and response["context"]["version"] == version, "Search context applicability mismatch")
            require(len(response["results"]) <= args["top_k"], "Response exceeds requested bound")
            for row in response["results"]:
                if row["source_scope"] == "project":
                    require(project is not None and row["project_id"] == project and scope != "bmc_official", "Cross-project evidence rejected")
                else:
                    require(row["source_scope"] == "bmc_official" and row["project_id"] is None and scope != "project", "Source scope mismatch")
                key = (index, row["chunk_id"])
                require(key not in rows, "Duplicate chunk identity")
                rows[key] = row
        if tool == "get_section":
            section_project = args.get("project_id")
            require(section_project in {None, project}, "Section project mismatch")
            require(all(type(args.get(k)) is int and 0 <= args[k] <= 2 for k in ("context_before", "context_after")), "Bounded section context required")
            matches = [(key, row) for key, row in rows.items() if row["chunk_id"] == args["chunk_id"] and row["document_id"] == response["document_id"]]
            require(bool(matches), "Section has no preceding authorized search lineage")
            owners = {(row["source_scope"], row["project_id"]) for _, row in matches}
            require(len(owners) == 1, "Conflicting scopes for the same section identity")
            scope, owner = owners.pop()
            require(scope == "bmc_official" or section_project == owner, "Private section needs its explicit project")
            chunk_ids = [c["chunk_id"] for c in response["chunks"]]
            require(response["selected_chunk_id"] == args["chunk_id"] and args["chunk_id"] in chunk_ids
                    and len(chunk_ids) == len(set(chunk_ids)), "Missing or ambiguous selected section")
            sections[index] = {key for key, _ in matches}
    require(sum(c["tool"] == "search_docs" for c in calls) <= 3, "Search budget exceeded")
    source_by_id = {}
    for source in sources:
        require(source["source_id"] not in source_by_id, "Duplicate source ID")
        source_by_id[source["source_id"]] = source
        if source["kind"] == "official_documentation":
            require(source["project_id"] is None, "Official evidence cannot own a project")
        else:
            require(source["project_id"] == project, "Source project mismatch")
            if source["kind"] == "project_documentation":
                require(project is not None, "Project documentation requires an authorized project")
        if source["product"] == "unknown" or source["version"] == "unknown":
            require(bool(source["limitations"]), "Unknown applicability needs a limitation")
        if source["origin"] == "knowledge":
            key = (source["search_call"], source["chunk_id"])
            require(key in rows and source["section_call"] in sections and key in sections[source["section_call"]], "Citation lacks matching expanded search evidence")
            row = rows[key]
            kind = "official_documentation" if row["source_scope"] == "bmc_official" else "project_documentation"
            require(source["kind"] == kind and source["document_id"] == row["document_id"] and source["project_id"] == row["project_id"], "Citation identity mismatch")
            require(source["source_ref"] in {row["source_url"], row["source_path"]} - {None}, "Citation locator mismatch")
            require(source["product"] in row["product_ids"] or source["product"] == "unknown", "Unsupported source product")
            require(source["version"] in row["versions"] or source["version"] == "unknown", "Unsupported source version")
        else:
            require(source["search_call"] is None and source["section_call"] is None, "Supplied evidence cannot invent retrieval")
            require(bool(source["supplied_by"]), "Supplied source origin missing")
    claim_ids = set()
    for claim in packet["claims"]:
        require(claim["claim_id"] not in claim_ids, "Duplicate claim ID")
        claim_ids.add(claim["claim_id"])
        for source_id in claim["source_ids"]:
            require(source_id in source_by_id, "Unresolved claim citation")
            source = source_by_id[source_id]
            if claim["version_specific"] and claim["assessment"] == "supported":
                require(product != "unknown" and version != "unknown" and source["product"] == product and source["version"] == version, "Version-specific claim lacks applicable evidence")
    decision = packet["decision"]
    if decision == "ready_documentary":
        require(bool(sources) and product != "unknown" and version != "unknown", "Ready requires scoped usable evidence")
        require(not packet["limitations"], "Unresolved limitations require partial evidence")
        require(not any(s["limitations"] for s in sources), "Source limitations require partial evidence")
        require(all(c["assessment"] == "supported" for c in packet["claims"]), "Unresolved claims require partial evidence")
    if decision == "partial_evidence":
        require(bool(packet["limitations"]), "Partial evidence needs explicit limitations")
    document = packet["document"]
    if document is not None:
        validate_schema(read_json(ROOT / "schemas/technical-document.schema.json"), document)
        require(document["environment"] is None and document["verified_deployed_version"] == "unverified", "Phase 1 cannot certify a deployment")
        require(document["project_id"] == project and document["product"] == product and document["documented_product_version"] == version, "Document context mismatch")
        require(set(document["source_refs"]) == set(source_by_id), "Document source ledger mismatch")
        require(document["classification"] == "internal" and document["redaction_status"] == "pending_review", "Document needs internal privacy review")
    destination = packet["destination"]
    if destination["kind"] == "file":
        require(destination["explicitly_authorized"] and destination["outside_source_repository"] and destination["outside_knowledge_roots"], "Unsafe or unconfirmed output destination")
    # Destination assertions are supplied review records, never filesystem permission checks.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    args = parser.parse_args()
    try:
        validate_packet(read_json(args.packet))
    except (ValueError, OSError, KeyError, TypeError):
        print("FAIL: invalid documentary packet; review scope, citations and output metadata")
        return 1
    print("PASS: documentary packet structure and lineage (offline; no truth or permission certification)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
