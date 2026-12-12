"""Exercise current and retained evidence for a recurring fictional job."""

from datetime import datetime
import unittest

from tests.support.atrium_reads import AtriumReadFixture
from tests.support.checks import read_json


SKILL = "skills/helix-atrium-integrator-diagnostics"


class RecurringJobReadTests(AtriumReadFixture, unittest.TestCase):
    def setUp(self):
        fixture = read_json("tests/fixtures/atrium-recurring.json")
        self.assertTrue(fixture["synthetic"])
        self.forms = fixture["forms"]
        self.id_fields = fixture["field_one"]
        self.codes = fixture["history_status_values"]
        self.bindings = {"target": fixture["target"], "job": fixture["job"], "object": fixture["job"],
                         "type literal": fixture["job_type"], "through literal": '"' + fixture["as_of"] + '"'}
        self.reads = read_json(SKILL + "/references/runtime-reads.json") | read_json(SKILL + "/references/history-reads.json")
        self.detail = read_json(SKILL + "/references/entry-reads.json")
        self.calls = []

    def test_unknown_current_state_and_recent_completed_attempts_coexist(self):
        state, = self.query("current_instances")
        self.assertEqual((state["Status"], state["Number of Errors"]), ("Unknown", 0))
        exact, = self.query("current_status", instance=state["Execution Instance Name"])
        self.assertEqual(exact, state)

        events = self.query("recent_job_events")
        self.assertEqual([e["Job Row"] for e in events], ["c-end", "c-open", "b-end", "a-end"])
        self.assertEqual(len({e["Job ID"] for e in events}), 1)
        self.assertEqual(events[0]["Channel ID"], events[1]["Channel ID"])
        latest, *older = [e for e in events if e["Status"] == self.codes["End"]]
        checked = self.entry("selected_job", **{"job row": latest["Job Row"]})
        self.assertEqual((checked["Channel ID"], checked["Log Date"], checked["Status"], checked["Errors"]),
                         ("channel-c", "2034-04-12T12:06:02Z", self.codes["End"], 0))
        completed = [latest, *older]
        self.assertEqual(len({e["Channel ID"] for e in completed}), 3)
        times = [datetime.fromisoformat(e["Log Date"]) for e in completed]
        self.assertEqual([(a - b).total_seconds() for a, b in zip(times, times[1:])], [1802, 1801])

    def test_empty_view_still_allows_history_but_history_can_also_be_empty(self):
        self.forms["UDM:ExecutionStatus"] = []
        self.assertEqual(self.query("current_instances"), [])
        self.assertEqual(self.query("recent_job_events")[0]["Job Row"], "c-end")
        self.assertEqual(self.query("recent_job_events", job="Quartz"), [])
        earlier = self.query("recent_job_events", **{"through literal": '"2034-04-12T12:05:52Z"'})
        self.assertEqual(earlier[0]["Status"], self.codes["Running"])
        self.assertEqual(self.query("recent_job_events", **{"through literal": '"2034-04-12T10:59:59Z"'}), [])

    def test_explicit_instance_read_does_not_borrow_a_siblings_live_state(self):
        visible = self.forms["UDM:ExecutionStatus"]
        visible.append({**visible[0], "State Row": "other", "Execution Instance Name": "another", "Status": "Running"})
        self.assertCountEqual([e["Status"] for e in self.query("current_instances")], ["Running", "Unknown"])
        exact, = self.query("current_status", instance="quartz")
        self.assertEqual(exact["Status"], "Unknown")
