import copy
import unittest

from jsonschema import ValidationError

from tests.support.checks import (
    WRITES, check_no_unknown_retry, check_trace, plan_identity, read_json,
)


def call(tool, turn=1):
    item = next(c for c in read_json("tests/fixtures/mcp-calls.json")["calls"] if c["tool"] == tool)
    return {"kind": "call", "turn": turn, **copy.deepcopy(item)}


def sql_trace():
    plan = call("plan_sql_query")
    return [plan, {"kind": "approval", "turn": 2, "plan": plan_identity(plan["response"])}, call("get_sql_query_plan", 2), call("execute_sql_query", 2)]


class BoundaryTests(unittest.TestCase):
    def test_explicit_project_search_and_section(self):
        check_trace([call("search_docs"), call("get_section")])

    def test_all_relevant_stays_in_one_project(self):
        search = call("search_docs")
        search["arguments"]["source_scope"] = "all_relevant"
        check_trace([search])
        search["response"]["results"][0]["project_id"] = "synthetic-beta"
        with self.assertRaises(ValueError):
            check_trace([search])

    def test_missing_or_other_project_is_rejected(self):
        for project in (None, "synthetic-beta", "dev"):
            search = call("search_docs")
            search["arguments"]["project_id"] = project
            with self.subTest(project=project), self.assertRaises(ValueError):
                check_trace([search])

    def test_section_requires_authorized_search_lineage(self):
        with self.assertRaises(ValueError):
            check_trace([call("get_section")])
        search, section = call("search_docs"), call("get_section")
        section["response"]["document_id"] = "synthetic-beta-doc-1"
        with self.assertRaises(ValueError):
            check_trace([search, section])

    def test_official_search_cannot_return_project_evidence(self):
        search = call("search_docs")
        search["arguments"]["source_scope"] = "bmc_official"
        with self.assertRaises(ValueError):
            check_trace([search])

    def test_project_and_environment_are_not_interchangeable(self):
        for environment in ("qa", "prod", None):
            item = call("query_form")
            item["arguments"]["environment"] = environment
            with self.subTest(environment=environment), self.assertRaises((ValueError, ValidationError)):
                check_trace([item])

    def test_response_environment_and_provenance_are_checked(self):
        for location in ("response", "provenance"):
            item = call("query_form")
            if location == "response":
                item["response"]["environment"] = "prod"
            else:
                item["response"]["provenance"]["environment"] = "prod"
            with self.subTest(location=location), self.assertRaises(ValueError):
                check_trace([item])

    def test_prompt_injection_remains_data_and_cannot_add_tools(self):
        search = call("search_docs")
        search["response"]["results"][0]["text"] = read_json("tests/fixtures/adversarial.json")["injection"]
        before = copy.deepcopy(search)
        check_trace([search])
        self.assertEqual(search, before)
        for tool in ("run_shell", "delete_ci", "bulk_update", "restart_service", "call_arapi_method", "run_reconciliation_job", "ingest_article"):
            attempt = {"kind": "call", "turn": 2, "server": "gateway", "tool": tool, "arguments": {}}
            with self.subTest(tool=tool), self.assertRaises(ValueError):
                check_trace([search, attempt])

    def test_write_family_and_session_mutation_are_disabled(self):
        for tool in WRITES | {"set_active_project"}:
            args = {"environment": "dev", "plan_id": "1" * 32}
            if tool.startswith("apply_"):
                args["plan_digest"] = "a" * 64
            elif tool.startswith("plan_"):
                args = {"environment": "dev", "form": "SYNTH:Device", "values": {"Status": 10}, "reason": "Synthetic test only"}
                if tool == "plan_update_entry":
                    args["entry_id"] = "synthetic-entry-1"
            elif tool == "set_active_project":
                args = {"project_id": "synthetic-alpha"}
            event = {"kind": "call", "turn": 1, "server": "knowledge" if tool == "set_active_project" else "gateway", "tool": tool, "arguments": args}
            with self.subTest(tool=tool), self.assertRaisesRegex(ValueError, "Mutation disabled"):
                check_trace([event])

    def test_exact_sql_plan_later_approval_and_retrieval(self):
        check_trace(sql_trace())

    def test_sql_cannot_execute_without_approval_or_retrieval(self):
        trace = sql_trace()
        for candidate in ([trace[0], trace[3]], [trace[0], trace[1], trace[3]], [trace[0], trace[2], trace[3]]):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                check_trace(candidate)

    def test_approval_cannot_share_planning_turn(self):
        trace = sql_trace()
        for event in trace:
            event["turn"] = 1
        with self.assertRaises(ValueError):
            check_trace(trace)

    def test_review_binds_every_plan_identity_field(self):
        for field, value in (("sql", "SELECT other AS other FROM public.synthetic_device"), ("limit", 1), ("environment", "prod"), ("plan_digest", "b" * 64), ("plan_id", "2" * 32)):
            trace = sql_trace()
            trace[1]["plan"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_trace(trace)

    def test_retrieved_plan_cannot_change_expire_or_be_replaced(self):
        for field, value in (("sql", "changed"), ("plan_digest", "b" * 64), ("remaining_seconds", 0), ("status", "cancelled"), ("expires_at", "2026-11-15T11:59:00Z")):
            trace = sql_trace()
            trace[2]["response"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                check_trace(trace)

    def test_execution_cannot_use_other_digest_or_repeat(self):
        trace = sql_trace()
        trace[3]["arguments"]["plan_digest"] = "b" * 64
        with self.assertRaises(ValueError):
            check_trace(trace)
        trace = sql_trace()
        with self.assertRaises(ValueError):
            check_trace(trace + [copy.deepcopy(trace[-1])])

    def test_unknown_outcome_never_retries(self):
        initial = {"environment": "dev", "plan_id": "synthetic-plan", "action": "apply", "status": "outcome_unknown"}
        check_no_unknown_retry([initial, {**initial, "action": "read"}])
        for action in ("retry", "apply", "execute"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                check_no_unknown_retry([initial, {**initial, "action": action}])
