"""Run the shipped AR selections against fictional tables. No MCP or Helix connection."""

import unittest

from tests.support.atrium_reads import AtriumReadFixture
from tests.support.checks import read_json


class AtriumHistoryReadTests(AtriumReadFixture, unittest.TestCase):
    def setUp(self):
        fixture = read_json("tests/fixtures/atrium-history.json")
        self.assertTrue(fixture["synthetic"])
        self.forms = fixture["forms"]
        self.id_fields = fixture["field_one"]
        self.reads = read_json("skills/helix-atrium-integrator-diagnostics/references/history-reads.json")
        self.detail = read_json("skills/helix-atrium-integrator-diagnostics/references/entry-reads.json")
        self.bindings = {"job": fixture["job"], "target": fixture["target"],
                         "error code": fixture["status_values"]["Error"], "end code": fixture["status_values"]["End"]}
        self.calls = []

    def test_latest_attempt_and_last_failure_have_different_identities(self):
        latest, active = self.query("latest_run")
        self.assertEqual((latest["Job Row"], latest["Errors"]), ("j-clean", 0))
        self.assertEqual((active["Job Row"], active["Errors"]), ("j-active", 2))
        failed, older = self.query("last_failure")
        self.assertEqual((failed["Job Row"], failed["Status"], failed["Errors"]), ("j-fail", 8, 1))
        self.assertEqual((older["Job Row"], older["Status"], older["Errors"]), ("j-old", 4, 0))
        self.assertEqual(self.query("last_failure", job="Clover"), [])

    def test_tied_times_survive_the_page_boundary_as_distinct_candidates(self):
        rows = self.forms["UDM:JobLog"]
        failed = next(row for row in rows if row["Job Row"] == "j-fail")
        for key in ("j-tie-b", "j-tie-a"):
            rows.append({**failed, "Job Row": key, "Channel ID": key})
        first = self.query("last_failure")
        second = self.query("last_failure", offset=len(first))
        self.assertEqual([r["Job Row"] for r in first + second], ["j-fail", "j-tie-a", "j-tie-b", "j-old"])
        self.assertEqual(len({r["Log Date"] for r in (first + second)[:3]}), 1)

    def test_follow_parent_edges_and_attribute_only_the_failing_copy(self):
        selected = self.query("last_failure")[0]
        failed = self.entry("selected_job", **{"job row": selected["Job Row"]})
        self.assertEqual(failed, {k: selected[k] for k in failed})
        entries = self.query("children", **{"parent channel": failed["Channel ID"]})
        self.assertEqual({edge["Logging Object Type"] for edge in entries}, {"JOBENTRY"})
        failing_entries = []
        for edge in entries:
            row, = self.query("job_entry", **{"entry channel": edge["Channel ID"]})
            self.assertEqual(row["Job Entry Name"], edge["Object Name"])
            if row["Errors"]:
                failing_entries.append(edge)
        entry, = failing_entries
        self.assertEqual(entry["Channel ID"], "entry-load")
        trans_edge, = self.query("children", **{"parent channel": entry["Channel ID"]})
        self.assertEqual(trans_edge["Logging Object Type"], "TRANS")
        transformation, = self.query("transformation", transformation=trans_edge["Object Name"],
                                     **{"transformation channel": trans_edge["Channel ID"]})
        self.assertEqual((transformation["Transform Row"], transformation["Errors"]), ("t-bad", 1))
        steps = self.query("children", **{"parent channel": transformation["Channel ID"]})
        copies = []
        for edge in steps:
            self.assertEqual(edge["Logging Object Type"], "STEP")
            step, = self.query("step", transformation=transformation["Trans Name"], step=edge["Object Name"],
                               copy=edge["Object Copy"], **{"step channel": edge["Channel ID"]})
            copies.append((step["Step Row"], step["CopyNr"], step["Errors"]))
        self.assertEqual(copies, [("s-good", 0, 0), ("s-bad", 1, 1)])
        detail = self.entry("step_detail", **{"step row": copies[1][0]})
        self.assertEqual((detail["Step Name"], detail["CopyNr"], detail["Channel ID"]), ("Read Shape", 1, "step-amber"))
        self.assertIn("Missing polygon code", detail["Log"])
        self.assertEqual(self.query("step", transformation="Sift Shapes", step="Read Shape", copy=0,
                                    **{"step channel": "step-amber"}), [])
        self.assertLessEqual(len(self.calls), 16)

    def test_parent_channel_entry_layout_preserves_job_and_entry_scope(self):
        entries = self.forms["UDM:JobEntryLog"]
        for row in entries:
            row["Channel ID"] = "job-amber"
        entries.append({**entries[0], "Entry Row": "another", "Channel ID": "different-attempt"})
        match, = self.query("job_entry_by_parent", **{"job channel": "job-amber", "entry name": "Load Shapes"})
        self.assertEqual(match["Entry Row"], "invoke")

    def test_missing_edges_use_corroborated_carte_candidates_and_keep_source_of_step(self):
        self.forms["UDM:LoggingChannelLog"] = []
        self.forms["UDM:StepLog"] = []
        failed = self.query("last_failure")[0]
        self.assertEqual(self.query("children", **{"parent channel": failed["Channel ID"]}), [])
        job = self.entry("job_corroboration", **{"job row": failed["Job Row"]})
        candidates = self.query("carte_candidates", transformation="Sift Shapes", **{"carte ID": job["Carte Object ID"]})
        match, = candidates
        self.assertIn("child channel " + match["Channel ID"], job["Log Field"])
        self.assertIn("Read Shape copy 1", job["Log Field"])
        self.assertEqual(match["Transform Row"], "t-bad")
        self.assertEqual(self.query("step", transformation="Sift Shapes", step="Read Shape", copy=1,
                                    **{"step channel": match["Channel ID"]}), [])
        foreign = next(row for row in self.forms["UDM:TransformationLog"] if row["Transform Row"] == "t-foreign")
        foreign["Carte Object ID"] = job["Carte Object ID"]
        candidates = self.query("carte_candidates", transformation="Sift Shapes", **{"carte ID": job["Carte Object ID"]})
        self.assertEqual({row["Transform Row"] for row in candidates}, {"t-bad", "t-foreign"})
        # An absent parent detail removes the only independent child-channel link.
        source = next(row for row in self.forms["UDM:JobLog"] if row["Job Row"] == failed["Job Row"])
        source["Log Field"] = None
        self.assertIsNone(self.entry("job_corroboration", **{"job row": failed["Job Row"]})["Log Field"])

    def test_transformation_detail_is_an_exact_read_separate_from_candidate_search(self):
        row, = self.query("transformation", transformation="Sift Shapes", **{"transformation channel": "trans-sift"})
        detail = self.entry("transformation_detail", **{"transformation row": row["Transform Row"]})
        self.assertEqual((detail["Channel ID"], detail["Errors"]), ("trans-sift", 1))
        self.assertNotIn("Log Field", row)
        self.assertIn("Input validation failed", detail["Log Field"])

    def test_operational_manifest_has_only_the_requested_gateway_reads(self):
        manifest = read_json("skills/manifest.json")
        row = next(row for row in manifest["skills"] if row["name"] == "helix-atrium-integrator-diagnostics")
        self.assertEqual(row["operational_tools"]["knowledge"], [])
        self.assertEqual(set(row["operational_tools"]["gateway"]), {
            "list_targets", "list_form_fields", "get_form_field_definition",
            "get_form_field_selection_values", "query_form", "get_entry",
        })
        self.assertEqual({spec["form"] for spec in self.reads.values()}, set(self.forms))
