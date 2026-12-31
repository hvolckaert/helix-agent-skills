"""Interpret a bounded fictional single-entry write transcript entirely offline."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from scripts.validate_documentary import ROOT, read_json, require, validate_schema


# Deliberately narrow exercise policy, independent of what a packet requests.
FORM = "SYNTH:Training"
FIELDS = {"create": {"Label", "TrainingCode"}, "update": {"Label"}}
PROJECT = "synthetic-alpha"
PLAN_FIELDS = {
    "plan_id", "plan_digest", "operation", "environment", "form", "entry_id",
    "current_values", "proposed_values", "reason", "expires_at", "status",
}
WRITE_MODELS = {"0.18.0": "gateway-write-responses.json", "0.20.0": "gateway-0.20.0-writes.json"}
PLAN_EXTENSIONS = {"create_backend", "instance_id", "precondition"}
ORDER = ("plan", "display", "approval", "retrieve", "apply")
PENDING = ("plan_recorded", "awaiting_write_approval", "awaiting_retrieval", "awaiting_simulated_apply")
PREFLIGHT = {"project_id", "environment", "operation", "form", "entry_id", "values", "reason",
             "policy_allowed", "account_allowed", "impact_review", "impact_assessed"}


def keys(obj, expected):
    require(isinstance(obj, dict) and obj.keys() == expected, "Unexpected fixture fields")


def same(left, right):
    # Type-sensitive comparison preserves distinctions like false versus zero.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(right, sort_keys=True, allow_nan=False)


def instant(value):
    require(isinstance(value, str) and value.endswith("Z"), "Expected a UTC fixture timestamp")
    return datetime.fromisoformat(value)


def write_response_schema(contracts, tool):
    model = contracts["model_by_tool"][tool]
    return {"$ref": f"#/$defs/{model}", "$defs": contracts["$defs"]}


def check_request(request, gateway_version):
    keys(request, PREFLIGHT)
    op = request["operation"]
    require(request["project_id"] == PROJECT and request["environment"] == "dev", "Fixture scope mismatch")
    require(op in FIELDS and request["form"] == FORM, "Outside synthetic form/operation scope")
    require(request["entry_id"] == (None if op == "create" else "row-demo"), "Unexpected entry identity")
    values = request["values"]
    require(isinstance(values, dict) and values and values.keys() <= FIELDS[op],
            "Fields outside operation-specific allowlist")
    if None in values.values():
        # Label is the fictional form's only optional CHAR field.
        require(gateway_version == "0.20.0" and op == "update" and values == {"Label": None},
                "A clear requires one optional CHAR field and the update contract")
    else:
        minimum = 0 if gateway_version == "0.20.0" else 1
        require(all(isinstance(v, str) and minimum <= len(v) <= 128 for v in values.values()),
                "This fictional form accepts bounded text values")
    require(isinstance(request["reason"], str) and 10 <= len(request["reason"].strip()) <= 512,
            "Explicit bounded reason required")
    require(isinstance(request["impact_review"], str) and request["impact_review"].strip(),
            "Missing manual impact assessment")
    for key in ("policy_allowed", "account_allowed", "impact_assessed"):
        require(type(request[key]) is bool, "Invalid synthetic access evidence")


def check_plan(plan, request, gateway_version):
    optional = PLAN_EXTENSIONS.intersection(plan) if gateway_version == "0.20.0" else set()
    keys(plan, PLAN_FIELDS | optional)
    require(plan.get("create_backend") is None and plan.get("instance_id") is None,
            "A generic AR plan cannot carry a CMDB identity")
    for key in ("environment", "form", "operation", "entry_id", "reason"):
        require(plan[key] == request[key], "Plan differs from the scoped request")
    require(same(plan["proposed_values"], request["values"]), "Changed proposed values")
    current = plan["current_values"]
    if request["operation"] == "create":
        require(current is None and plan.get("precondition") is None, "Unexpected create precondition")
    else:
        keys(current, request["values"].keys())
        require(all(v is None or isinstance(v, str) for v in current.values()), "Invalid original field type")
        token = plan.get("precondition")
        require(token is None or token.strip(), "Invalid update precondition")
        if None in request["values"].values():
            require(isinstance(current["Label"], str) and token is not None,
                    "A clear requires the exact original string and Modified Date token")
    require(re.fullmatch(r"[0-9a-f]{32}", plan["plan_id"]) and
            re.fullmatch(r"[0-9a-f]{64}", plan["plan_digest"]), "Invalid plan binding")
    require(plan["status"] == "pending", "Plan is no longer pending")


def provenance(result, schema, operation, backend, identity, recorded_at):
    validate_schema(schema, result)
    source = result["source"]
    require(result["environment"] == "dev" and source["backend"] == backend and
            source["operation"] == operation and all(source.get(k) == v for k, v in identity.items()),
            "Read evidence belongs to a different operation or record")
    require(result["cached"] is False and result["cache_reads"] == []
            and result["policy_versions"].keys() == {"dev"}, "Missing fresh DEV provenance")
    acquired = instant(result["data_read_at"])
    require(acquired <= instant(result["read_at"]) <= recorded_at, "Invalid provenance chronology")
    return acquired


def apply_outcome(result, plan, prov_schema, attempted_at, recorded_at):
    required = {"plan_id", "operation", "environment", "form", "status", "entry_id", "reused_result"}
    require(isinstance(result, dict) and required <= result.keys(), "Incomplete applied result")
    require(result.get("create_backend") is None and result.get("instance_id") is None,
            "Unexpected CMDB apply identity")
    for key in ("plan_id", "operation", "environment", "form"):
        require(result[key] == plan[key], "Apply response identity mismatch")
    require(result["status"] == "applied" and type(result["reused_result"]) is bool, "Unexpected apply result")
    entry = result["entry_id"]
    require(entry is None or isinstance(entry, str) and bool(entry.strip()), "Invalid returned entry ID")
    if plan["operation"] == "update":
        require(entry == plan["entry_id"], "Wrong update entry")
    if result["reused_result"]:
        return "historical_result"
    verification = result.get("verification")
    if verification is None:
        return "applied_unverified"
    lists = [verification[k] for k in ("matched_fields", "differing_fields", "unverified_fields")]
    require(all(isinstance(group, list) for group in lists), "Invalid verification groups")
    fields = [field for group in lists for field in group]
    require(len(set(fields)) == len(fields) and set(fields) == plan["proposed_values"].keys(),
            "Verification field coverage mismatch")
    matched, different, unknown = lists
    status = "different" if different else "unavailable" if unknown else "matched"
    require(verification["status"] == status, "Inconsistent comparison")
    observed = verification.get("read_at")
    if observed is None:
        reason = "entry_id_unavailable" if entry is None else "read_failed"
        require(verification.get("reason") == reason, "Missing verification failure reason")
        require(status == "unavailable" and not matched and verification.get("provenance") is None,
                "Completed comparison needs attributable read-back")
    else:
        reason = "unsupported_or_unavailable_values" if unknown else None
        require(verification.get("reason") == reason, "Verification reason contradicts comparison")
        require(entry is not None, "Unavailable create identity")
        stamp = provenance(verification["provenance"], prov_schema, "verify_write", "arapi",
                           {"form": FORM, "entry_id": entry}, recorded_at)
        require(attempted_at <= stamp == instant(observed), "Comparison predates this attempt")
    return {"matched": "completed_verified", "different": "applied_different",
            "unavailable": "applied_unverified"}[status]


def check_call(event, request, plan, catalog):
    stage = event["stage"]
    operation = request["operation"]
    tool = {"plan": f"plan_{operation}_entry", "retrieve": "get_write_plan",
            "apply": f"apply_{operation}_entry"}[stage]
    payload = "error" if "error" in event else "response"
    fields = {"stage", "turn", "recorded_at", "server", "tool", "arguments", payload}
    if stage == "plan":
        expected = {k: request[k] for k in ("environment", "form", "values", "reason")}
        if operation == "update":
            expected["entry_id"] = request["entry_id"]
    else:
        expected = {"environment": "dev", "plan_id": plan["plan_id"]}
        if stage == "apply":
            fields.update(("attempted_at", "policy_allowed", "account_allowed"))
            expected["plan_digest"] = plan["plan_digest"]
    keys(event, fields)
    require(event["server"] == "gateway" and event["tool"] == tool, "Wrong recorded server or tool")
    validate_schema(catalog[tool]["input_schema"], event["arguments"])
    require(same(expected, event["arguments"]), "Recorded arguments differ from reviewed scope")


def failure_outcome(event):
    error = event["error"]
    keys(error, {"code", "operation_id"})
    require(all(isinstance(v, str) and v.strip() for v in error.values()), "Missing sanitized failure")
    blocked = {"FORM_WRITE_CONFLICT", "FORM_WRITE_DISABLED", "FORM_WRITE_FIELD_NOT_ALLOWED",
               "FORM_WRITE_FORM_NOT_ALLOWED", "WRITE_PLAN_EXPIRED", "WRITE_PLAN_MISMATCH"}
    if event["stage"] == "apply" and error["code"] not in blocked:
        return "outcome_unknown"
    return "blocked"


def validate_fixture(packet, *, gateway_version="0.18.0"):
    require(gateway_version in WRITE_MODELS, "Unsupported Gateway write contract")
    keys(packet, {"synthetic", "actual_execution", "request", "events"})
    require(packet["synthetic"] is True and packet["actual_execution"] is False, "Synthetic material required")
    request, events = packet["request"], packet["events"]
    check_request(request, gateway_version)
    require(isinstance(events, list) and len(events) <= len(ORDER), "Unexpected or repeated events")
    allowed = request["policy_allowed"] and request["account_allowed"] and request["impact_assessed"]
    if not allowed:
        require(not events, "Recorded action after denied preflight")
        return "blocked"
    catalog = read_json(ROOT / "contracts/gateway.tools.json")["tools"]
    write_contracts = read_json(ROOT / "contracts" / WRITE_MODELS[gateway_version])
    if gateway_version == "0.20.0":
        catalog["plan_update_entry"]["input_schema"] = write_contracts["update_input_schema"]
    prov_schema = read_json(ROOT / "contracts/response-subsets.json")["responses"]["gateway.get_entry"]["properties"]["provenance"]
    op = request["operation"]
    plan = None
    previous_time = None
    previous_turn = 0
    decision = "awaiting_plan"
    for index, event in enumerate(events):
        stage = ORDER[index]
        now, turn = instant(event["recorded_at"]), event["turn"]
        require(type(turn) is int and turn >= max(1, previous_turn) and
                (previous_time is None or now >= previous_time), "Invalid event ordering")
        if event["stage"] == "approval" and event.get("decision") in ("reject", "withdraw"):
            keys(event, {"stage", "turn", "recorded_at", "actor", "decision", "plan_id", "plan_digest"})
            require(decision in {"awaiting_write_approval", "awaiting_retrieval", "awaiting_simulated_apply"},
                    "No open review to decline")
            require(event["actor"] == "human" and turn > previous_turn and
                    all(event[k] == plan[k] for k in ("plan_id", "plan_digest")),
                    "Refusal must be a later human decision on the displayed plan")
            approved = decision != "awaiting_write_approval"
            require(event["decision"] != "withdraw" or approved, "No prior approval to withdraw")
            require(index == len(events) - 1, "Review closed; no further plan activity")
            return "approval_withdrawn" if approved else "review_refused"
        require(event["stage"] == stage, "Missing, reordered or repeated stage")
        if stage == "approval":
            require(turn > previous_turn, "Approval must follow the display turn")
        if stage in {"display", "apply"}:
            require(turn == previous_turn, "Review plan immediately and retrieve in the attempt turn")
        previous_time, previous_turn = now, turn
        common = {"stage", "recorded_at", "turn"}
        if stage == "display":
            keys(event, common | {"plan", "impact_review", "preconditions"})
            require(same(event["plan"], plan) and event["impact_review"] == request["impact_review"],
                    "Incomplete or changed plan display")
            rule = "modified_date_and_requested_fields" if op == "update" else "new_entry"
            require(event["preconditions"] == rule, "Missing review of preconditions")
        elif stage == "approval":
            keys(event, common | {"actor", "decision", "plan_id", "plan_digest"})
            require(event["actor"] == "human" and event["decision"] == "approve" and
                    all(event[k] == plan[k] for k in ("plan_id", "plan_digest")), "Missing exact human approval")
        else:
            check_call(event, request, plan, catalog)
            if stage == "apply":
                attempted = instant(event["attempted_at"])
                require(instant(events[index - 1]["recorded_at"]) <= attempted <= now and
                        attempted < instant(plan["expires_at"]), "Attempt outside plan lifetime or before lookup")
                require(event["policy_allowed"] is True and event["account_allowed"] is True,
                        "Current permissions missing")
            if "error" in event:
                require(index == len(events) - 1, "Stop after error; no retry or substitution")
                return failure_outcome(event)
            result = event["response"]
            validate_schema(write_response_schema(write_contracts, event["tool"]), result)
            if stage == "plan":
                check_plan(result, request, gateway_version)
                plan = result
            elif stage == "retrieve":
                require(same({k: v for k, v in result.items() if k != "provenance"}, plan),
                        "Retrieved plan changed or is no longer pending")
                identity = {k: plan[k] for k in ("plan_id", "plan_digest", "form", "entry_id")}
                read = provenance(result["provenance"], prov_schema, "get_write_plan", "gateway", identity, now)
                require(read >= instant(events[index - 1]["recorded_at"]), "Lookup predates approval")
            else:
                outcome = apply_outcome(result, plan, prov_schema, attempted, now)
                if None in plan["proposed_values"].values() and outcome in {"applied_unverified", "applied_different"}:
                    return "outcome_unknown"
                return outcome
        require(now < instant(plan["expires_at"]), "Expired plan")
        decision = PENDING[index]
    return decision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--gateway-version", choices=WRITE_MODELS, default="0.18.0")
    args = parser.parse_args()
    try:
        decision = validate_fixture(read_json(args.packet), gateway_version=args.gateway_version)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        print("FAIL: invalid synthetic write review or unsafe continuation")
        return 1
    print(f"PASS: {decision} (synthetic transcript, zero live operations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
