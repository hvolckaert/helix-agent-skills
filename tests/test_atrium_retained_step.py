"""Replay a historical step attribution after the job and transformation summaries rotated."""

import unittest
from datetime import datetime
from pathlib import Path
from runpy import run_path

from tests.support.atrium_reads import AtriumReadFixture
from tests.support.checks import read_json


SKILL = "skills/helix-atrium-integrator-diagnostics"
compare = run_path(str(Path(__file__).resolve().parents[1] / SKILL / "scripts/throughput.py"))["compare"]


class RetainedStepTests(AtriumReadFixture, unittest.TestCase):
    def setUp(self):
        fixture = read_json("tests/fixtures/atrium-retained-step.json")
        self.assertTrue(fixture["synthetic"])
        self.forms = fixture["forms"]
        self.id_fields = fixture["field_one"]
        self.job = fixture["prior_gateway_observation"]
        self.target = fixture["configured_entry"]
        self.window = fixture["sample_window"]
        self.bindings = {"target": fixture["target"]}
        self.reads = read_json(SKILL + "/references/runtime-reads.json")
        self.calls = []

    def retained_step(self):
        entries = self.query("attempt_entries", job=self.job["Job Name"],
                             **{"job ID literal": '"' + self.job["Job ID"] + '"',
                                "carte ID": self.job["Carte Object ID"]})
        self.assertEqual({row["Entry Row"] for row in entries}, {"start", "invoke"})
        invocation, = [row for row in entries if row["Job Entry Name"] == self.target["alias"]]
        self.assertGreater(invocation["Log Date"], self.job["data_read_at"])
        step, = self.query("attempt_step", transformation=self.target["transformation"], step="Fold", copy=0,
                           **{"carte ID": invocation["Carte Object ID"]})
        self.assertEqual(step["Trans ID"], self.target["trans_id"])
        self.assertEqual(len({self.job["Batch ID"], invocation["Batch ID"], step["Batch ID"]}), 3)
        edge, = self.query("step_edge", step=step["Step Name"],
                           **{"step channel": step["Channel ID"], "step type": "STEP",
                              "child batch literal": '"' + step["Batch ID"] + '"'})
        self.assertEqual(edge["Object Copy"], str(step["CopyNr"]))
        parents = self.query("transformation_edge", transformation=step["Trans Name"],
                             **{"parent channel": edge["Parent Channel ID"], "transformation type": "TRANS",
                                "trans ID literal": '"' + step["Trans ID"] + '"',
                                "child batch literal": '"' + step["Batch ID"] + '"'})
        return step, parents

    def test_compare_two_intervals_from_the_confirmed_branch(self):
        step, parents = self.retained_step()
        parent, = parents
        rows = self.query("performance_with_carte", transformation=parent["Object Name"],
                          step=step["Step Name"], copy=step["CopyNr"],
                          **{"carte ID": step["Carte Object ID"], "trans ID literal": '"' + parent["Object ID"] + '"',
                             "child batch literal": '"' + parent["Batch ID"] + '"',
                             "start literal": '"' + self.window[0] + '"', "end literal": '"' + self.window[1] + '"'})
        self.assertEqual([row["Sample Row"] for row in rows], ["first", "middle", "last"])
        samples = [{"series": [row["Carte Object ID"], row["Batch ID"], row["Step Name"], row["CopyNr"], "Lines Written"],
                    "time": int(datetime.fromisoformat(row["Log Date"]).timestamp()),
                    "sequence": row["Sequence Nr"], "count": row["Lines Written"]} for row in rows]
        self.assertEqual(compare(samples, "interval"), [3, 1])
        self.assertEqual(len(self.calls), 5)

    def test_step_edge_pointing_at_another_attempt_cannot_verify_the_parent(self):
        self.forms["UDM:LoggingChannelLog"][0]["Parent Channel ID"] = "trans-blue"
        _, parents = self.retained_step()
        self.assertEqual(parents, [])
        self.assertNotIn("UDM:StepPerformanceLog", [call["form"] for call in self.calls])
