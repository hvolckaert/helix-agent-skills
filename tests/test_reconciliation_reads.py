"""Exercise the installed query examples on fictional rows, without a Gateway."""

import re
import unittest

from tests.support.checks import check_call, check_scope, read_json


class ReconciliationReadTests(unittest.TestCase):
    def setUp(self):
        self.reads = read_json("skills/helix-reconciliation-diagnostics/references/history-reads.json")
        fixture = read_json("tests/fixtures/reconciliation-history.json")
        self.assertTrue(fixture["synthetic"])
        self.forms = fixture["forms"]
        self.keys = {**fixture["selection"], "target": "dev"}

    def query(self, selection):
        # Only the three predicate forms in the example are modeled: string or
        # numeric equality, and a fixed substring. This is not an ARAPI emulator.
        args = self.reads[selection].copy()
        for field in ("environment", "form", "qualification"):
            args[field] = re.sub(r"<([^<>]+)>", lambda m: self.keys[m[1]], args[field])
        call = {"server": "gateway", "tool": "query_form", "arguments": args}
        check_call(call)
        check_scope(call, environment=self.keys["target"])
        rows = self.forms[args["form"]]
        for term in args["qualification"].split(" AND "):
            predicate = re.fullmatch(r"""'([^']+)' (=|LIKE) (?:"([^"]*)"|(0))""", term)
            self.assertIsNotNone(predicate, term)
            field, op, value, zero = predicate.groups()
            if op == "LIKE":
                self.assertRegex(value, r"^%[^%_]+%$")
                rows = [row for row in rows if value[1:-1] in row[field]]
            else:
                rows = [row for row in rows if row[field] == (0 if zero else value)]
        for order in reversed(args.get("sort", [])):
            rows = sorted(rows, key=lambda row: row[order["field"]], reverse=order["direction"] == "desc")
        offset = args.get("offset", 0)
        return [{field: row[field] for field in args["fields"]} for row in rows[offset:offset + args["limit"]]]

    def select_history(self):
        run, = self.query("selected_run")
        self.keys["run.instanceId"] = run["instanceId"]
        event, = self.query("selected_event")
        self.keys["event.Job Event ID"] = event["Job Event ID"]
        detail, = self.query("retained_failures")
        self.keys.update({"detail.Request ID": detail["Request ID"], "detail.CIInstanceId": detail["CIInstanceId"]})

    def test_distinct_job_run_event_and_ci_keys(self):
        self.select_history()
        self.assertEqual(self.keys["run.instanceId"], "run-oak")
        self.assertEqual(self.keys["event.Job Event ID"], "00035")
        self.assertEqual(self.keys["detail.Request ID"], "00047")
        marker, = self.query("last_participation")
        self.assertEqual(marker["LastREJobrunId"], "run-oak")
        for key, wrong in (("CI.DatasetId", "Training.Green"), ("CI.ClassId", "Training_Service"),
                           ("CI.InstanceId", "host-fir"), ("run.instanceId", "00021")):
            with self.subTest(key=key):
                original = self.keys[key]
                self.keys[key] = wrong
                self.assertEqual(self.query("last_participation"), [])
                self.keys[key] = original
        for wrong in ("00021", "run-oak"):
            self.keys["event.Job Event ID"] = wrong
            self.assertEqual(self.query("retained_failures"), [])

    def test_every_query_template_binds_the_selected_environment_offline(self):
        for target in ("dev", "qa", "prod"):
            with self.subTest(target=target):
                self.keys["target"] = target
                self.select_history()
                self.assertTrue(self.query("last_participation"))
                self.assertTrue(self.query("known_blank_required_field"))

    def test_replaced_evidence_can_leave_both_historical_lookups_empty(self):
        self.select_history()
        self.assertTrue(self.query("last_participation"))
        self.assertTrue(self.query("retained_failures"))
        self.forms["Training:Host"][0]["LastREJobrunId"] = "run-later"
        self.forms["CMDB:JobRunInfo"] = []
        self.assertEqual(self.query("last_participation"), [])
        self.assertEqual(self.query("retained_failures"), [])
        self.assertEqual(self.query("selected_event")[0]["FailedCIs"], 1)

    def test_known_reason_is_scoped_and_projects_only_the_detail_id(self):
        self.select_history()
        self.assertEqual(self.query("known_blank_required_field"), [{"Request ID": "00047"}])
        row = self.forms["CMDB:JobRunInfo"][0]
        for field, other in (("Module Name", 1), ("Job Run Instance Id", "00036"),
                             ("Request ID", "00048"), ("CIInstanceId", "host-fir"),
                             ("JobRunFailure_ErrorDesciption", "training: updating instance"),
                             ("JobRunFailure_ErrorDesciption", "training: required field cannot be blank")):
            with self.subTest(field=field, other=other):
                self.forms["CMDB:JobRunInfo"] = [{**row, field: other}]
                self.assertEqual(self.query("known_blank_required_field"), [])
