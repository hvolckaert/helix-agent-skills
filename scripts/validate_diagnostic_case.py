"""Check synthetic Phase 3 evidence and review metadata, entirely offline.

This development oracle is deliberately limited to the fictional field mapping in
the bundled fixtures. It neither diagnoses real CMDB data nor certifies claims,
human consent, effective permissions, redaction or client enforcement. It never
calls MCP tools, executes source text, writes reports or performs remediation.
"""

import argparse
from datetime import datetime
from pathlib import Path

from scripts.validate_documentary import ROOT, read_json, require, validate_schema

ALLOWED = {"query_form", "get_entry", "health_check"}
IDENTITY_FIELDS = {"instance_id": "InstanceId", "dataset": "DatasetId", "class_id": "ClassId"}


def keyed(items):
    result = {item["id"]: item for item in items}
    require(len(result) == len(items), "Duplicate local evidence ID")
    return result


def compound(identity):
    return tuple(identity[key] for key in IDENTITY_FIELDS)


def recorded_rows(recording):
    result = recording.get("response", {})
    return [entry["values"] for entry in result.get("entries", [])] + (
        [result["entry"]["values"]] if "entry" in result else [])


def validate_case(case):
    validate_schema(read_json(ROOT / "schemas/diagnostic-case.schema.json"), case)
    ctx = case["context"]
    require(ctx["project_id"] == ctx["authorized_project_id"], "Project authorization mismatch")
    sources, recordings = keyed(case["sources"]), keyed(case["recordings"])
    entities, relationships = keyed(case["entities"]), keyed(case["relationships"])
    keyed(case["findings"])
    require(not (entities.keys() & relationships.keys()), "Ambiguous subject ID")
    catalogs = read_json(ROOT / "contracts/gateway.tools.json")["tools"]
    responses = read_json(ROOT / "contracts/response-subsets.json")["responses"]
    warnings = set()
    for recording in recordings.values():
        tool, args = recording["tool"], recording["arguments"]
        # Native Knowledge lineage is checked by validate_documentary, not guessed
        # from a section alone. This case format accepts supplied sources instead.
        require(recording["server"] == "gateway" and tool in ALLOWED,
                "Recording outside this fixture profile; no writes, SQL or new tools")
        validate_schema(catalogs[tool]["input_schema"], args)
        require(args.get("environment") == ctx["environment"], "Explicit target mismatch")
        if tool in {"query_form", "get_entry"}:
            fields = args.get("fields")
            require(isinstance(fields, list) and 0 < len(fields) <= 100 and len(set(fields)) == len(fields),
                    "Explicit unique bounded fields required")
        if tool == "query_form":
            require(type(args.get("limit")) is int and 1 <= args["limit"] <= 100,
                    "Explicit bounded page required")
            require(type(args.get("offset")) is int and 0 <= args["offset"] <= 100000,
                    "Explicit bounded offset required")
            require(bool(args.get("qualification")), "Explicit fixture selection required")
        if "error" in recording:
            warnings.add("sanitized_recorded_error")
            continue
        result = recording["response"]
        validate_schema(responses["gateway." + tool], result)
        require(result["environment"] == ctx["environment"], "Response target mismatch")
        prov = result["provenance"]
        require(prov["environment"] == ctx["environment"] and prov["source"]["operation"] == tool,
                "Provenance target or operation mismatch")
        for key in ("form", "entry_id"):
            if key in args:
                require(result.get(key) == args[key] and prov["source"].get(key) == args[key],
                        "Response or provenance source identity mismatch")
        require(datetime.fromisoformat(prov["data_read_at"]) <= datetime.fromisoformat(prov["read_at"]),
                "Data read cannot follow read completion")
        if prov["cached"] or any(c["cached"] for c in prov["cache_reads"]):
            warnings.add("cached_evidence")
        if tool == "query_form":
            require(all(result[k] == args[k] for k in ("offset", "limit")), "Pagination mismatch")
            require(len(result["entries"]) <= args["limit"], "Page exceeds requested bound")
            # The projected response may omit the total or return null.
            # A count that disagrees with the visible page cannot certify coverage.
            if args["offset"] > 0 or result.get("total") != len(result["entries"]):
                require(case["coverage"]["status"] == "partial", "Incomplete population requires partial coverage")
        for row in recorded_rows(recording):
            require(set(row) <= set(args["fields"]), "Unrequested data fields")
            for field in ("DatasetId", "SourceDatasetId", "DestinationDatasetId"):
                if field in row:
                    require(row[field] in ctx["datasets"], "Unscoped dataset in supplied rows")
    for source in sources.values():
        require(source["project_id"] in {None, ctx["project_id"]}, "Source project mismatch")
        require(source["environment"] in {None, ctx["environment"]}, "Source environment mismatch")
        require(source["product"] == ctx["product"], "Source product mismatch")
        if source["kind"] not in {"mapping", "rule", "article"}:
            require(source["project_id"] == ctx["project_id"] and source["environment"] == ctx["environment"],
                    "Operational evidence requires explicit project and target")
        rec = source["recording_id"]
        require(rec is None or rec in recordings, "Unknown recording reference")

    def source_for(ref, kinds):
        require(ref in sources and sources[ref]["kind"] in kinds, "Missing or inapplicable source kind")
        source = sources[ref]
        require(source["version"] == ctx["documentary_version"], "Source version mismatch")
        return source

    def observation_rows(ref):
        source = source_for(ref, {"observation"})
        rec = source["recording_id"]
        require(rec in recordings and "response" in recordings[rec], "Entity requires successful recorded evidence")
        return recorded_rows(recordings[rec])

    identities = set()
    for entity in entities.values():
        identity = entity["identity"]
        require(identity["dataset"] in ctx["datasets"], "Unscoped entity dataset")
        key = compound(identity)
        require(key not in identities, "Repeated compound identity must not create another entity")
        identities.add(key)
        matches = [row for row in observation_rows(entity["source_ref"])
                   if all(row.get(field) == identity[key] for key, field in IDENTITY_FIELDS.items())]
        require(bool(matches) and any(all(k in row and row[k] == v for k, v in entity["attributes"].items())
                                     for row in matches), "Entity differs from raw fixture observation")
    for relationship in relationships.values():
        require(relationship["dataset"] in ctx["datasets"], "Unscoped relationship dataset")
        for role in ("source", "destination"):
            require(relationship[role]["dataset"] in ctx["datasets"], "Unscoped endpoint dataset")
        expected = {"RelationshipId": relationship["id"], "DatasetId": relationship["dataset"],
                    "ClassId": relationship["class_id"]}
        for role in ("source", "destination"):
            expected.update({role.title() + field: relationship[role][key] for key, field in IDENTITY_FIELDS.items()})
        require(any(all(row.get(k) == v for k, v in expected.items())
                    for row in observation_rows(relationship["source_ref"])), "Edge roles differ from raw fixture")
        if relationship["rule_ref"] is not None:
            source_for(relationship["rule_ref"], {"rule"})
    for finding in case["findings"]:
        require(set(finding["subject_refs"]) <= entities.keys() | relationships.keys(), "Unresolved subject")
        require(bool(finding["source_refs"]) and set(finding["source_refs"]) <= sources.keys(), "Unresolved finding evidence")
        if finding["rule_ref"] is not None:
            source_for(finding["rule_ref"], {"rule"})
            require(finding["rule_ref"] in finding["source_refs"], "Rule missing from finding ledger")
        if finding["category"] != "observed_fact":
            require(finding["assessment"] in {"hypothesis", "unknown"}, "Candidate cannot become a confirmed diagnosis")
            require(bool(finding["alternatives"] and finding["limitations"] and finding["next_evidence"]),
                    "Hypothesis needs alternatives, limits and discriminating evidence")
        if finding["assessment"] == "supported":
            for ref in finding["source_refs"]:
                source_for(ref, {"observation", "rule", "mapping", "configuration", "log", "verification"})
    for ref in case["causal_evidence_refs"]:
        source = source_for(ref, {"cause"})
        require(ctx["incident_id"] is not None and source["incident_id"] == ctx["incident_id"],
                "Causal evidence must identify the same incident")
    if case["root_cause_status"] == "confirmed":
        require(bool(case["causal_evidence_refs"]), "Cause needs independent attributable evidence")
    resolution = case["resolution"]
    if resolution is not None:
        action = source_for(resolution["action_ref"], {"resolution"})
        check = source_for(resolution["verification_ref"], {"verification"})
        require(ctx["incident_id"] is not None and action["incident_id"] == check["incident_id"] == ctx["incident_id"],
                "Resolution and verification must refer to the same incident")
        require(check["outcome"] == "success" and action["event_at"] is not None and check["event_at"] is not None,
                "Resolution needs attributable successful timed post-check")
        require(datetime.fromisoformat(check["event_at"]) > datetime.fromisoformat(action["event_at"]),
                "Verification must follow the applied action")
    for duplicate in case["duplicate_candidates"]:
        require(duplicate["source_ref"] in sources and sources[duplicate["source_ref"]]["kind"] == "article",
                "Duplicate candidate needs supplied article evidence")
    article = case["article"]
    require((article is not None) == (case["decision"] == "draft_for_review"), "Draft decision and metadata disagree")
    if article is not None:
        require(case["workflow"] == "curation" and resolution is not None, "Article needs curation and verified resolution")
        validate_schema(read_json(ROOT / "schemas/knowledge-article.schema.json"), article)
        require(article["project_id"] == ctx["project_id"] and article["product"] == ctx["product"]
                and article["affected_versions"] == [ctx["documentary_version"]], "Article applicability mismatch")
        require(article["classification"] == "internal" and article["redaction_status"] == "pending_review"
                and article["indexing_status"] == "not_requested", "Article requires private human review, no indexing")
        require(article["resolution_verified"] and article["root_cause_status"] == case["root_cause_status"],
                "Resolution and causal status must stay separate")
        require(set(article["source_refs"]) <= sources.keys() and set(resolution.values()) <= set(article["source_refs"]),
                "Article omits resolution lineage")
        require(any(sources[ref]["kind"] == "observation" and sources[ref]["incident_id"] == ctx["incident_id"]
                    for ref in article["source_refs"]), "Article omits same-incident symptom evidence")
        require(set(case["causal_evidence_refs"]) <= set(article["source_refs"]), "Article omits causal evidence")
    return {"workflow": case["workflow"], "decision": case["decision"], "warnings": sorted(warnings),
            "actual_execution": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        validate_case(read_json(args.fixture))
    except (ValueError, OSError, KeyError, TypeError):
        print("FAIL: invalid synthetic diagnostic case; review scope, evidence and review metadata")
        return 1
    print("PASS: synthetic diagnostic structure and lineage; no live execution or truth certification")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
