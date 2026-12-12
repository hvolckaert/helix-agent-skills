"""Validate recorded synthetic Gateway evidence; never execute SQL or call tools.

This offline development oracle checks identities and review ordering. It is not
a SQL parser, client adapter, permission engine or proof of real human consent.
"""

import argparse
from datetime import datetime
from pathlib import Path

from scripts.validate_documentary import ROOT, read_json, require, validate_schema

DATABASE = {"list_database_objects", "list_database_columns", "describe_database_object"}
FORMS = {"list_forms", "list_form_fields", "get_form_field_definition", "list_form_views",
         "get_form_view_definition", "get_form_field_selection_values",
         "get_form_field_menu_metadata", "resolve_form_field_menu_values"}
SQL = {"plan_sql_query", "get_sql_query_plan", "execute_sql_query"}
IDENTITY = ("plan_id", "plan_digest", "environment", "sql", "limit", "expires_at")


def identity(plan):
    return {key: plan[key] for key in IDENTITY}


def pending(plan):
    require(plan["status"] == "pending" and plan["remaining_seconds"] > 0,
            "Plan is not pending and unexpired")
    require(datetime.fromisoformat(plan["expires_at"]) > datetime.fromisoformat(plan["server_time"]),
            "Plan expired at recorded server time")


def validate_fixture(packet):
    validate_schema(read_json(ROOT / "schemas/gateway-fixture.schema.json"), packet)
    ctx = packet["context"]
    require(ctx["project_id"] == ctx["authorized_project_id"], "Documentary project mismatch")
    catalog = read_json(ROOT / "contracts/gateway.tools.json")["tools"]
    responses = read_json(ROOT / "contracts/response-subsets.json")["responses"]
    schema_mode = packet["profile"] == "ar-schema"
    allowed = FORMS | {"list_database_objects", "describe_database_object"} if schema_mode else DATABASE | SQL
    forms, fields, views, objects, described = set(), {}, {}, set(), set()
    ids, warnings = set(), set()
    plan = None
    plan_turn = None
    display_turn = None
    retrieved_turn = None
    approved = retrieved = attempted = failed = False
    last_turn = 0
    calls = 0
    decision = "partial_evidence" if schema_mode else "proposal_only"
    for index, event in enumerate(packet["events"]):
        turn = event["turn"]
        require(turn >= last_turn, "Recorded turns must be ordered")
        previous_turn, last_turn = last_turn, turn
        kind = event["kind"]
        if kind in {"display", "approval"}:
            require(not schema_mode and plan is not None and not attempted and not failed,
                    "No review event without an available plan")
            expected = identity(plan)
            if kind == "display":
                expected.update({key: plan[key] for key in ("status", "server_time", "remaining_seconds")})
            require(event["plan"] == expected, "Review must bind exact SQL, identity, expiry and display timing")
            if kind == "display":
                require(display_turn is None and not approved and turn == plan_turn,
                        "Display the plan in the planning turn")
                display_turn = turn
                decision = "awaiting_sql_approval"
            else:
                if event["decision"] in {"reject", "withdraw"}:
                    require(display_turn is not None and turn > previous_turn, "Decision must follow the last review turn")
                    require(event["decision"] != "withdraw" or approved, "No prior approval to withdraw")
                    require(index == len(packet["events"]) - 1, "Review closed; no further plan activity")
                    decision = "approval_withdrawn" if approved else "review_refused"
                    break
                require(display_turn is not None and turn > display_turn and not approved,
                        "Explicit human approval must follow the display turn")
                approved = True
                decision = "awaiting_retrieval"
            continue
        require(display_turn != turn, "End the planning turn after displaying the plan")
        calls += 1
        require(event["id"] not in ids, "Duplicate response ID")
        ids.add(event["id"])
        tool, args = event["tool"], event["arguments"]
        require(tool in allowed, "Tool outside synthetic profile; no writes or bypasses")
        if retrieved and not attempted and tool not in {"get_sql_query_plan", "execute_sql_query"}:
            retrieved = False
            decision = "awaiting_retrieval"
        validate_schema(catalog[tool]["input_schema"], args)
        require(args.get("environment") == ctx["environment"], "Explicit target mismatch")
        if "limit" in catalog[tool]["input_schema"]["properties"]:
            require(type(args.get("limit")) is int and 1 <= args["limit"] <= 100,
                    "Explicit bounded fixture limit required")
        if "offset" in catalog[tool]["input_schema"]["properties"]:
            require(type(args.get("offset")) is int and 0 <= args["offset"] <= 100000,
                    "Explicit bounded fixture offset required")
        if tool == "list_database_objects":
            require(args.get("include_system") is False, "System catalog expansion excluded")
        if "form" in args:
            require(args["form"] == ctx["selected_form"] and args["form"] in forms,
                    "Form must match selected catalog evidence")
        if "field_id" in args:
            require(args["field_id"] in fields.get(args["form"], {}), "Unknown field ID")
        if "view_id" in args:
            require(args["view_id"] in views.get(args["form"], {}), "Unknown view ID")
        if tool in {"list_database_columns", "describe_database_object"}:
            require((args["schema"], args["object_name"]) in objects, "Undiscovered database object")
        if tool == "plan_sql_query":
            require(plan is None and not failed and not attempted, "No automatic replacement or retry")
            require(bool(described), "SQL proposal lacks supplied column metadata")
            require(ctx["sql_policy_allowed"], "SQL planning policy denied")
        if tool == "get_sql_query_plan":
            require(plan is not None and approved and not attempted and not failed,
                    "Retrieve only after exact later approval")
            require(args["plan_id"] == plan["plan_id"], "Different plan retrieved")
        if tool == "execute_sql_query":
            require(plan is not None and retrieved and approved and not attempted and not failed,
                    "No attempt without unchanged retrieval; no retries")
            require(turn == retrieved_turn, "Re-retrieve the plan after another recorded turn")
            require(args["plan_id"] == plan["plan_id"] and args["plan_digest"] == plan["plan_digest"],
                    "Execution identity mismatch")
            require(ctx["ar_admin"] and ctx["sql_policy_allowed"], "Execution permissions absent")
            attempted = True
        if "error" in event:
            warnings.add("sanitized_error")
            if tool in SQL:
                failed = True
                decision = "outcome_unknown" if attempted else "blocked"
            continue
        result = event["response"]
        validate_schema(responses["gateway." + tool], result)
        require(result["environment"] == ctx["environment"], "Response target mismatch")
        if tool in DATABASE:
            require(ctx["ar_admin"] and ctx["sql_policy_allowed"], "Successful admin metadata lacks permission evidence")
        if "provenance" in result:
            prov = result["provenance"]
            require(prov["environment"] == ctx["environment"] and prov["source"]["operation"] == tool,
                    "Provenance target or operation mismatch")
            for key, source_key in (("form", "form"), ("field_id", "field_id"), ("view_id", "view_id"),
                                    ("schema", "schema_name"), ("object_name", "object_name"),
                                    ("plan_id", "plan_id"), ("plan_digest", "plan_digest")):
                if key in args and source_key in prov["source"]:
                    require(args[key] == prov["source"][source_key], "Provenance source identity mismatch")
            require(datetime.fromisoformat(prov["data_read_at"]) <= datetime.fromisoformat(prov["read_at"]),
                    "Data acquisition cannot follow recorded read completion")
            if prov["cached"] or any(c["cached"] for c in prov["cache_reads"]):
                warnings.add("cached_evidence")
        if "form" in result:
            require(result["form"] == args.get("form"), "Response form mismatch")
        for key in ("offset", "limit"):
            if key in result and key in args:
                require(result[key] == args[key], "Response pagination mismatch")
        collection = {"list_forms": "forms", "list_form_fields": "fields", "list_form_views": "views",
                      "list_database_objects": "objects", "list_database_columns": "columns"}.get(tool)
        if collection:
            require(len(result[collection]) <= result["limit"], "Page exceeds requested bound")
            if "total" in result and result["offset"] + len(result[collection]) < result["total"]:
                warnings.add("partial_page")
        if result.get("truncated"):
            warnings.add("truncated")
        if tool == "list_forms":
            forms.update(f["name"] for f in result["forms"])
        elif tool == "list_form_fields":
            existing = fields.setdefault(args["form"], {})
            for field in result["fields"]:
                require(field["id"] not in existing or field == existing[field["id"]], "Conflicting field identity")
                existing[field["id"]] = field
            if len({f["name"] for f in existing.values()}) < len(existing):
                warnings.add("duplicate_field_names")
        elif "field" in result:
            field = result["field"]
            require(all(field[k] == fields[args["form"]][args["field_id"]][k] for k in ("id", "name", "datatype")),
                    "Field definition or mapping identity mismatch")
            if tool == "get_form_field_definition":
                warnings.add("declared_not_effective_permissions")
                if field["limits"]["status"] != "supported" or field["default_value"]["status"] in {"redacted", "unsupported"}:
                    warnings.add("partial_definition")
            if tool == "get_form_field_selection_values":
                require(field["datatype"] == "ENUM", "ENUM mapping applied to another datatype")
                require(len({v["number"] for v in field["values"]}) == len(field["values"]), "Duplicate ENUM numbers")
            if "has_menu" in field:
                require(field["has_menu"] == (field["menu_name"] is not None and field["menu_style"] is not None),
                        "Inconsistent menu association")
            if tool == "resolve_form_field_menu_values":
                require(field["limit"] == args["limit"] and len(field["values"]) <= field["limit"], "Menu limit mismatch")
                require(field["has_menu"] == (field["menu_type"] is not None), "Menu type mismatch")
                require(field["has_menu"] or not (field["values"] or field["truncated"]), "No-menu response contains values")
                if field["truncated"]:
                    warnings.add("truncated_menu")
                warnings.add("menu_values_are_supplied_not_resolved_here")
        elif tool == "list_form_views":
            views[args["form"]] = {v["id"]: v for v in result["views"]}
            require(len(views[args["form"]]) == len(result["views"]), "Duplicate view IDs")
        elif tool == "get_form_view_definition":
            view = result["view"]
            require(all(view[k] == views[args["form"]][args["view_id"]][k] for k in ("id", "name", "locale", "view_type")), "View identity mismatch")
            selected = args.get("field_ids")
            require(bool(selected) and len(selected) == len(set(selected)), "Explicit unique view field IDs required")
            require(set(selected) <= fields[args["form"]].keys(), "Unknown selected view field")
            require(len(view["fields"]) <= args["limit"] and len({f["id"] for f in view["fields"]}) == len(view["fields"]), "Invalid view page")
            for field in view["fields"]:
                require(field["id"] in selected, "View returned unselected field")
                require(all(field[k] == fields[args["form"]][field["id"]][k] for k in ("name", "datatype")), "View field identity mismatch")
                require(field["present_in_view"] or not field["view_properties"], "Absent field has view properties")
            if result["offset"] + len(view["fields"]) < result["total"]:
                warnings.add("partial_view")
        elif tool == "list_database_objects":
            objects.update((o["schema_name"], o["name"]) for o in result["objects"])
        elif tool in {"list_database_columns", "describe_database_object"}:
            actual = (result["schema_name"], result["object_name"]) if tool == "list_database_columns" else (result["object"]["schema_name"], result["object"]["name"])
            require(actual == (args["schema"], args["object_name"]), "Column/object identity mismatch")
            require(len({c["name"] for c in result["columns"]}) == len(result["columns"]), "Ambiguous columns")
            if result["columns"]:
                described.add(actual)
        elif tool == "plan_sql_query":
            pending(result)
            require(all(result[k] == args[k] for k in ("sql", "limit", "environment")), "Plan differs from proposed statement")
            plan = result
            plan_turn = turn
            decision = "plan_not_displayed"
        elif tool == "get_sql_query_plan":
            pending(result)
            require(identity(result) == identity(plan), "Retrieved plan changed, renewed or replaced")
            require(datetime.fromisoformat(result["server_time"]) >= datetime.fromisoformat(plan["server_time"]), "Plan clock moved backwards")
            require(result["remaining_seconds"] <= plan["remaining_seconds"], "Plan lifetime increased")
            retrieved = True
            retrieved_turn = turn
            decision = "awaiting_simulated_execution"
        elif tool == "execute_sql_query":
            require(all(result[k] == plan[k] for k in ("environment", "plan_id", "plan_digest", "limit")), "Execution result identity mismatch")
            require(result["columns"] and len({c.casefold() for c in result["columns"]}) == len(result["columns"]),
                    "Expected at least one unique output alias")
            require(result["row_count"] == len(result["rows"]) <= result["limit"], "Result row count or limit mismatch")
            require(all(set(row) == set(result["columns"]) for row in result["rows"]), "Result rows are not named alias mappings")
            require(not result["truncated"] or result["row_count"] == result["limit"],
                    "A truncated result must fill the Gateway row limit")
            if result["row_count"] == 0:
                warnings.add("no_matching_rows")
            decision = "supplied_result"
    return {"decision": decision, "recorded_calls": calls, "warnings": sorted(warnings), "actual_execution": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    try:
        result = validate_fixture(read_json(args.fixture))
    except (ValueError, OSError, KeyError, TypeError):
        print("FAIL: invalid synthetic Gateway fixture; review identities, bounds and exact-plan sequence")
        return 1
    print(f"PASS: {result['recorded_calls']} recorded calls; {result['decision']}; no SQL or MCP executed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
