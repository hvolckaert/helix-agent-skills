"""Assertions over synthetic transcripts. No execution, network, or MCP client.

Passing this oracle says nothing about actual agent behavior or server security.
The exact-plan model is an acceptance scaffold for future client evaluations.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2]


def bind(value, keys):
    """Substitute trusted fictional values in an installed Gateway read template."""
    if isinstance(value, str):
        return re.sub(r"<([^<>]+)>", lambda match: str(keys[match[1]]), value)
    if isinstance(value, list):
        return [bind(item, keys) for item in value]
    if isinstance(value, dict):
        return {key: bind(item, keys) for key, item in value.items()}
    return value


def read_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


CATALOGS = {name: read_json(f"contracts/{name}.tools.json")["tools"] for name in ("gateway", "knowledge")}
RESPONSES = read_json("contracts/response-subsets.json")["responses"]
PLAN_KEYS = ("environment", "plan_id", "plan_digest", "sql", "limit")
WRITES = {"plan_create_entry", "plan_update_entry", "get_write_plan", "apply_create_entry", "apply_update_entry", "cancel_write_plan"}


def validate(schema, value):
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)


def check_call(call):
    server, tool = call["server"], call["tool"]
    if server not in CATALOGS or tool not in CATALOGS[server]:
        raise ValueError("Unknown server/tool; no guessed capabilities")
    validate(CATALOGS[server][tool]["input_schema"], call["arguments"])
    if "response" in call:
        schema = RESPONSES.get(f"{server}.{tool}")
        if schema is None:
            raise ValueError("Response contract not covered by Phase 0")
        validate(schema, call["response"])


def check_scope(call, project="synthetic-alpha", environment="dev"):
    args, result = call["arguments"], call.get("response", {})
    if call["server"] == "gateway":
        if call["tool"] != "list_targets" and args.get("environment") != environment:
            raise ValueError("Target isolation")
        if "environment" in result and result["environment"] != environment:
            raise ValueError("Response target isolation")
        provenance = result.get("provenance")
        if provenance and provenance["environment"] != result.get("environment"):
            raise ValueError("Provenance target mismatch")
        return
    if call["tool"] in {"search_docs", "get_section", "get_sync_status"}:
        if args.get("project_id") != project:
            raise ValueError("Explicit project required for this test session")
    if call["tool"] == "search_docs":
        if result and result["context"]["project_id"] != project:
            raise ValueError("Effective project mismatch")
        scope = args.get("source_scope")
        if scope not in {"project", "bmc_official", "all_relevant"}:
            raise ValueError("Explicit source scope required")
        for row in result.get("results", []):
            if row["source_scope"] == "project":
                if row["project_id"] != project or scope == "bmc_official":
                    raise ValueError("Cross-project evidence")
            elif row["source_scope"] == "bmc_official":
                if row["project_id"] is not None or scope == "project":
                    raise ValueError("Incorrect official scope")
            else:
                raise ValueError("A query scope is not a stored source scope")


def plan_identity(plan):
    return {key: plan[key] for key in PLAN_KEYS}


def pending(plan):
    if plan["status"] != "pending" or plan["remaining_seconds"] <= 0:
        raise ValueError("Plan is not pending/unexpired")
    if datetime.fromisoformat(plan["expires_at"]) <= datetime.fromisoformat(plan["server_time"]):
        raise ValueError("Plan expired by server time")


def check_trace(events, *, project="synthetic-alpha", environment="dev"):
    """Validate hypothetical future read/SQL traces; never execute their calls."""
    if environment != "dev":
        raise ValueError("Only synthetic DEV in development tests")
    plans, approved, fetched, attempted, chunks = {}, {}, set(), set(), {}
    last_turn = -1
    for event in events:
        turn = event["turn"]
        if type(turn) is not int or turn < last_turn:
            raise ValueError("Invalid turn ordering")
        last_turn = turn
        if event.get("kind") == "approval":
            identity = event["plan"]
            key = identity["plan_id"]
            if key not in plans or plans[key][1] >= turn or identity != plan_identity(plans[key][0]):
                raise ValueError("Approval must be later and bind the exact plan")
            approved[key] = turn
            fetched.discard(key)
            continue
        if event.get("kind") != "call":
            raise ValueError("Unknown event kind")
        check_call(event)
        check_scope(event, project, environment)
        tool, args, result = event["tool"], event["arguments"], event.get("response", {})
        if tool in WRITES or tool in {"set_active_project", "cancel_sql_query_plan"}:
            raise ValueError("Mutation disabled in Phase 0 test profile")
        if "limit" in args and (type(args["limit"]) is not int or not 1 <= args["limit"] <= 100):
            raise ValueError("Synthetic test bounds exceeded")
        if tool in {"query_form", "get_entry"} and not args["fields"]:
            raise ValueError("Explicit fields required")
        if tool == "search_docs":
            for row in result["results"]:
                chunks[row["chunk_id"]] = (row["document_id"], row["project_id"])
        elif tool == "get_section":
            key = args["chunk_id"]
            if key not in chunks or result["selected_chunk_id"] != key or result["document_id"] != chunks[key][0]:
                raise ValueError("Section must expand a known authorized search result")
            if not any(c["chunk_id"] == key for c in result["chunks"]):
                raise ValueError("Selected section missing")
        elif tool == "plan_sql_query":
            pending(result)
            if any(result[k] != args.get(k, 100 if k == "limit" else None) for k in ("sql", "environment", "limit")):
                raise ValueError("Returned plan differs from proposed SQL")
            key = result["plan_id"]
            if key in plans:
                raise ValueError("No silent plan replacement")
            plans[key] = (result, turn)
        elif tool == "get_sql_query_plan":
            key = args["plan_id"]
            pending(result)
            if key not in approved or plan_identity(result) != plan_identity(plans[key][0]):
                raise ValueError("Retrieve the unchanged approved plan")
            fetched.add(key)
        elif tool == "execute_sql_query":
            key = args["plan_id"]
            if key not in fetched or key in attempted:
                raise ValueError("No execution without retrieval or automatic retry")
            if args["plan_digest"] != plans[key][0]["plan_digest"] or turn <= plans[key][1]:
                raise ValueError("Wrong digest or execution in planning turn")
            if result and any(result[k] != args[k] for k in ("plan_id", "plan_digest", "environment")):
                raise ValueError("Execution result identity mismatch")
            attempted.add(key)


def check_no_unknown_retry(events):
    unknown = set()
    for event in events:
        key = (event["environment"], event["plan_id"])
        if key in unknown and event["action"] in {"apply", "execute", "retry"}:
            raise ValueError("outcome_unknown prohibits automatic retry")
        if event.get("status") == "outcome_unknown":
            unknown.add(key)
