"""Replay the portable runtime queries and interval arithmetic without a server."""

from datetime import datetime
from pathlib import Path
from runpy import run_path
import unittest

from tests.support.atrium_reads import AtriumReadFixture
from tests.support.checks import read_json


SKILL = "skills/helix-atrium-integrator-diagnostics"
ROOT = Path(__file__).resolve().parents[1]
compare = run_path(str(ROOT / SKILL / "scripts/throughput.py"))["compare"]


class AtriumRuntimeReadTests(AtriumReadFixture, unittest.TestCase):
    def setUp(self):
        fixture = read_json("tests/fixtures/atrium-runtime.json")
        self.assertTrue(fixture["synthetic"])
        self.forms = fixture["forms"]
        self.id_fields = fixture["field_one"]
        self.types = fixture["types"]
        self.receipt = fixture["invocation_receipt"]
        self.observations = fixture["observations"]
        self.mode = fixture["performance_metadata"]["mode"]
        self.bindings = {"target": fixture["target"], "object": fixture["job"], "type literal": self.types["job"]}
        self.reads = read_json(SKILL + "/references/runtime-reads.json")
        self.detail = read_json(SKILL + "/references/entry-reads.json")
        self.calls = []

    def test_current_state_is_bound_by_object_type_and_instance(self):
        instances = self.query("instances")
        self.assertCountEqual([r["Execution Instance Name"] for r in instances], ["blue", "grey"])
        states = []
        for instance in instances:
            state, = self.query("current_status", instance=instance["Execution Instance Name"])
            states.append((state["Execution Instance Name"], state["Status"], state["Number of Errors"]))
        self.assertCountEqual(states, [("blue", "Running", 1), ("grey", "Stopped", 0)])
        self.assertEqual(self.query("current_status", instance="absent"), [])
        self.forms["UDM:ExecutionStatus"] = []
        self.assertEqual(self.query("current_status", instance="blue"), [])
        self.assertEqual(len(self.query("instances")), 2)

    def steps(self):
        r = self.receipt
        instances = self.query("instances", object=r["transformation"], **{"type literal": self.types["transformation"]})
        child, = [i for i in instances if i["Atrium Integrator Object ID"] == r["transformation_engine_id"]]
        self.assertEqual(child["Execution Instance Name"], r["transformation_instance"])
        return self.query("step_copies", transformation=child["Name"],
                          **{"transformation instance": child["Execution Instance Name"]})

    def test_running_job_with_empty_child_status_and_job_channel(self):
        r = self.receipt
        self.reads.update(read_json(SKILL + "/references/history-reads.json"))
        self.reads.update(read_json(SKILL + "/references/repository-reads.json"))
        job_state, = self.query("current_status", instance=r["job_instance"])
        self.assertEqual(job_state["Status"], "Running")
        self.assertEqual(self.query("current_instances", object=r["transformation"],
                                    **{"type literal": self.types["transformation"]}), [])
        candidates = self.query("step_candidates", transformation=r["transformation"])
        self.assertEqual({row["Execution Instance Name"] for row in candidates}, {"fold-blue", "fold-grey"})
        self.assertEqual({row["Transformation Name"] for row in candidates}, {r["transformation"]})

        event, = self.query("recent_job_events", job=r["job"],
                            **{"through literal": '"2032-05-10T12:00:30Z"'})
        self.assertEqual(event["Job Row"], r["job_log_row"])
        attempt = self.entry("job_attempt_identity", **{"job row": event["Job Row"]})
        self.assertEqual(self.query("children", **{"parent channel": attempt["Channel ID"]}), [])
        match, = self.query("logged_transformation", name=r["transformation"],
                            **{"carte ID": attempt["Carte Object ID"], "object ID": r["transformation_object_id"]})
        child = self.entry("matched_transformation_log", **{"transformation row": match["Transform Row"]})
        self.assertEqual(child["Channel ID"], r["transformation_channel"])
        edge, = self.query("children", **{"parent channel": child["Channel ID"]})
        self.assertEqual((edge["Logging Object Type"], edge["Object Name"], edge["Object Copy"]), ("STEP", "Fold", "0"))

        # The independent receipt binds the live instance to this job invocation.
        linked = [row for row in candidates if row["Execution Instance Name"] == r["transformation_instance"]]
        exact = self.query("step_copies", transformation=r["transformation"],
                           **{"transformation instance": r["transformation_instance"]})
        self.assertCountEqual([row["Step State Row"] for row in linked],
                              [row["Step State Row"] for row in exact])
        self.assertEqual({(row["Step Copy Number"], row["Status of the step"])
                          for row in linked if row["Step Name"] == "Fold"}, {(0, "Running"), (1, "Running")})
        self.assertLessEqual(len(self.calls), 16)

    def test_retained_step_channel_with_no_live_row_for_the_requested_instance(self):
        r = self.receipt
        self.reads.update(read_json(SKILL + "/references/history-reads.json"))
        self.forms["UDM:StepStatus"] = [row for row in self.forms["UDM:StepStatus"]
                                        if row["Execution Instance Name"] != r["transformation_instance"]]
        candidates = self.query("step_candidates", transformation=r["transformation"])
        self.assertEqual([row["Execution Instance Name"] for row in candidates], ["fold-grey"])
        edge, = self.query("children", **{"parent channel": r["transformation_channel"]})
        self.assertEqual(edge["Object Name"], "Fold")
        self.assertEqual(self.query("step_copies", transformation=r["transformation"],
                                    **{"transformation instance": r["transformation_instance"]}), [])

    def test_two_step_snapshots_preserve_parallel_copies_and_waiting_step(self):
        current_rows = self.steps()
        self.assertEqual({(r["Step Name"], r["Step Copy Number"], r["Status of the step"]) for r in current_rows},
                         {("Fold", 0, "Running"), ("Fold", 1, "Running"), ("Pack", 0, "Waiting")})
        earlier = self.observations["earlier_steps"]
        later = self.observations["later_steps"]
        self.assertFalse(earlier["cached"] or later["cached"])
        seconds = (datetime.fromisoformat(later["data_read_at"]) - datetime.fromisoformat(earlier["data_read_at"])).total_seconds()
        self.assertEqual(seconds, 20)
        for row in self.forms["UDM:StepStatus"]:
            key = row["Step State Row"]
            if key in earlier["counts_by_step_row"]:
                row["Number of Lines Written"] = earlier["counts_by_step_row"][key]
        previous = {(r["Step Name"], r["Step Copy Number"]): r["Number of Lines Written"] for r in self.steps()}
        deltas = {(r["Step Name"], r["Step Copy Number"]): r["Number of Lines Written"] - previous[r["Step Name"], r["Step Copy Number"]]
                  for r in current_rows}
        self.assertEqual(deltas, {("Fold", 0): 200, ("Fold", 1): 20, ("Pack", 0): 0})
        self.assertEqual(self.query("step_copies", transformation=self.receipt["transformation"],
                                    **{"transformation instance": self.receipt["job_instance"]}), [])

    def samples(self, copy=1):
        r = self.receipt
        attempt = self.entry("performance_attempt", **{"transformation row": r["transformation_log_row"],
                             "row field": self.id_fields["UDM:TransformationLog"]})
        self.assertEqual((attempt["Channel ID"], attempt["Trans Name"]), (r["transformation_channel"], r["transformation"]))
        args = {"trans ID literal": '"' + attempt["Trans ID"] + '"', "child batch literal": attempt["Batch ID"],
                "start literal": '"2032-05-10T12:00:00Z"', "end literal": '"2032-05-10T12:01:20Z"'}
        rows = self.query("performance", transformation=attempt["Trans Name"], step="Fold", copy=copy, **args)
        observation = self.observations["performance"]
        self.assertEqual(len(rows), observation["total_by_fold_copy"][str(copy)])
        self.assertEqual(self.calls[-1]["offset"], observation["offset"])
        result = []
        for row in reversed(rows):
            result.append({"series": [attempt["Channel ID"], row["Trans Name"], row["Step Name"], row["CopyNr"], "Lines Written"],
                           "sequence": row["Sequence Nr"], "time": int(datetime.fromisoformat(row["Log Date"]).timestamp()),
                           "count": row["Lines Written"]})
        return rows, result

    def test_child_batch_is_read_from_the_attributed_transformation(self):
        receipt = self.receipt
        job, = self.forms["UDM:JobLog"]
        job["Channel ID"] = None
        job["Carte Object ID"] = "job-local-key"
        self.assertEqual(job["Job Row"], receipt["job_log_row"])
        self.reads.update(read_json(SKILL + "/references/repository-reads.json"))
        self.assertEqual(self.query("logged_transformation", name=receipt["transformation"],
                                    **{"carte ID": job["Carte Object ID"],
                                       "object ID": receipt["transformation_object_id"]}), [])

        window = {"start literal": '"' + job["Start Date"] + '"',
                  "end literal": '"' + self.observations["current"]["data_read_at"] + '"'}
        candidates = self.query("child_log_candidates", transformation=receipt["transformation"],
                                **{"trans ID literal": '"' + receipt["transformation_object_id"] + '"'}, **window)
        self.assertEqual({row["Transform Row"]: row["Batch ID"] for row in candidates},
                         {"tr-b": 17, "tr-overlap": 18})

        # Only the independent invocation receipt identifies which overlapping row to read.
        linked, = [row for row in candidates if row["Transform Row"] == receipt["transformation_log_row"]]
        child = self.entry("performance_attempt", **{"transformation row": linked["Transform Row"],
                                                     "row field": self.id_fields["UDM:TransformationLog"]})
        self.assertEqual(child["Channel ID"], receipt["transformation_channel"])
        self.assertEqual(child["Batch ID"], linked["Batch ID"])
        self.assertNotEqual(child["Batch ID"], job["Batch ID"])
        rows = self.query("performance", transformation=child["Trans Name"], step="Fold", copy=1,
                          **{"trans ID literal": '"' + child["Trans ID"] + '"',
                             "child batch literal": child["Batch ID"]}, **window)
        self.assertEqual([row["Sample Row"] for row in rows], ["b3", "b2", "b1"])

    def test_compare_rates_for_one_attempt_and_copy_over_unequal_intervals(self):
        rows, samples = self.samples()
        self.assertEqual([r["Sample Row"] for r in rows], ["b7", "b6", "b5", "b3", "b2", "b1"])
        self.assertEqual(compare(samples[:3], self.mode), [10, 1])
        self.assertEqual([r["Input Buffer Rows"] for r in reversed(rows[-3:])], [0, 8, 36])
        self.assertIsNone(compare(samples[1:4], self.mode))  # Missing sequence 4
        self.assertIsNone(compare(samples[3:6], self.mode))  # Cumulative counter reset
        _, other = self.samples(copy=0)
        self.assertEqual(compare(other, self.mode), [10, 10])
        self.assertIsNone(compare([samples[0], other[1], samples[2]], self.mode))

    def test_interval_counts_use_their_own_elapsed_window_and_can_fall(self):
        _, samples = self.samples()
        interval = [{**sample, "count": n} for sample, n in zip(samples, [0, 100, 20])]
        self.assertEqual(compare(interval, "interval"), [10, 1])
        self.assertIsNone(compare(interval, "cumulative"))
        self.assertIsNone(compare(interval, "unverified"))

    def test_rows_tied_in_time_and_sequence_remain_distinct_across_pages(self):
        existing = self.forms["UDM:StepPerformanceLog"]
        row = next(r for r in existing if r["Sample Row"] == "b3")
        existing.extend({**row, "Sample Row": f"tie-{i}", "Lines Written": 221 + i} for i in range(11))
        args = {"trans ID literal": '"panels-b"', "child batch literal": 17,
                "start literal": '"2032-05-10T12:00:30Z"', "end literal": '"2032-05-10T12:00:30Z"'}
        first = self.query("performance", transformation="Fold Panels", step="Fold", copy=1, **args)
        second = self.query("performance", transformation="Fold Panels", step="Fold", copy=1, offset=len(first), **args)
        self.assertEqual((len(first), len(second)), (10, 2))
        self.assertEqual(len({r["Sample Row"] for r in first + second}), 12)
        self.assertEqual({r["Sequence Nr"] for r in first + second}, {3})
        self.assertEqual(len({r["Lines Written"] for r in first + second}), 12)

    def test_invalid_windows_do_not_produce_rates(self):
        _, samples = self.samples()
        window = samples[:3]
        for sample_count in (0, 1, 2):
            with self.subTest(sample_count=sample_count):
                self.assertIsNone(compare(window[:sample_count], self.mode))
        for replacement in [{"sequence": window[0]["sequence"]}, {"time": window[0]["time"]},
                            {"count": None}, {"count": -1}, {"series": None}]:
            with self.subTest(replacement=replacement):
                self.assertIsNone(compare([window[0], {**window[1], **replacement}, window[2]], self.mode))
        for i, value in enumerate(["other-attempt", "other-transform", "other-step", 2, "Lines Read"]):
            series = list(window[1]["series"])
            series[i] = value
            self.assertIsNone(compare([window[0], {**window[1], "series": series}, window[2]], self.mode))
