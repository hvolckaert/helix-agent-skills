"""Exercise the shipped repository and attempt selections against fictional UDM rows."""

from runpy import run_path
import unittest

from tests.support.atrium_reads import AtriumReadFixture
from tests.support.checks import ROOT, read_json


SKILL = "skills/helix-atrium-integrator-diagnostics"
decode = run_path(str(ROOT / SKILL / "scripts/repository_target.py"))["repository_target"]
prepare_read = run_path(str(ROOT / SKILL / "scripts/grouped_reads.py"))["prepare_read"]


class JobTransformationTests(AtriumReadFixture, unittest.TestCase):
    def setUp(self):
        fixture = read_json("tests/fixtures/atrium-job-transformations.json")
        self.assertTrue(fixture["synthetic"])
        self.forms = fixture["forms"]
        self.id_fields = fixture["field_one"]
        self.root = fixture["verified_root_directory_id"]
        self.reads = read_json(SKILL + "/references/repository-reads.json")
        self.detail = read_json(SKILL + "/references/entry-reads.json")
        self.bindings = {"target": "dev", "job": "Lantern Dispatch"}
        self.calls = []

    def resolve(self, owner, entry):
        kind, = self.query("entry_type", **{"type ID": entry["JobEntry Type ID"]})
        attr, = self.query("attribute_rows", **{"job ID": owner, "entry ID": entry["JobEntry ID"]})
        data = self.entry("invocation_attributes", **{"attribute row": attr["JobEntry Attribute ID"]})
        self.assertEqual((data["Job ID"], data["JobEntry ID"]), (owner, entry["JobEntry ID"]))
        target = decode(kind["Name"], data["Attributes String"])
        directory = self.root
        for segment in target["directory"].strip("/").split("/"):
            child, = self.query("directory", **{"parent ID": directory, "segment": segment})
            directory = child["Directory ID"]
        lookup = {"JOB": "saved_job", "TRANS": "saved_transformation"}[target["type"]]
        obj, = self.query(lookup, name=target["name"], **{"directory ID": directory})
        return obj

    def test_direct_and_nested_aliases_resolve_in_their_own_folders(self):
        root, = self.query("entry_points")
        direct, subjob, other = self.query("entries", **{"job ID": root["Job ID"]})[:3]
        other_type, = self.query("entry_type", **{"type ID": other["JobEntry Type ID"]})
        self.assertEqual(other_type["Name"], "SUCCESS")
        first = self.resolve(root["Job ID"], direct)
        nested = self.resolve(root["Job ID"], subjob)
        invoked, = self.query("entries", **{"job ID": nested["Job ID"]})
        second = self.resolve(nested["Job ID"], invoked)
        self.assertEqual((first["Name"], second["Name"]), ("Fold Sheets", "Fold Sheets"))
        self.assertEqual((first["Transformation ID"], nested["Job ID"], second["Transformation ID"]),
                         ("press", "j2", "stamp"))

    def test_empty_child_tree_does_not_erase_matches_or_imply_a_live_instance(self):
        attempt = self.entry("job_attempt_identity", **{"job row": "selected"})
        keys = {"carte ID": attempt["Carte Object ID"]}
        jobs = self.query("logged_subjob", name="Wrap Batch", **keys, **{"object ID": "j2"})
        self.assertEqual([j["Job Row"] for j in jobs], ["nested"])
        selections = {"name": "Fold Sheets", **keys, "object ID": "press"}
        match, = self.query("logged_transformation", **selections)
        exact = self.entry("matched_transformation_log", **{"transformation row": match["Run Row"]})
        self.assertEqual(exact, {k: match[k] for k in exact})
        self.assertEqual(match["Run Row"], "fold")
        self.assertEqual(self.query("logged_transformation", name="Fold Sheets",
                                    **keys, **{"object ID": "stamp"}), [])
        table = self.forms["UDM:TransformationLog"]
        table.append({**table[0], "Run Row": "retry", "Channel ID": "retry-channel"})
        self.assertEqual([r["Run Row"] for r in self.query("logged_transformation", **selections)],
                         ["fold", "retry"])
        self.assertNotIn("UDM:StepStatus", [call["form"] for call in self.calls])

    def test_foreign_keys_resolve_when_ar_row_keys_differ_from_repository_ids(self):
        for form in ("UDM:Repository:Job", "UDM:Repository:JobEntry", "UDM:Repository:JobEntryType",
                     "UDM:Repository:Transformation", "UDM:Repository:Directory"):
            self.id_fields[form] = "AR Key"
            for i, row in enumerate(self.forms[form]):
                row["AR Key"] = f"ar-{i}"
        root, = self.query("entry_points")
        self.assertNotEqual(root["AR Key"], root["Job ID"])
        entry = self.query("entries", **{"job ID": root["Job ID"]})[0]
        self.assertEqual(self.resolve(root["Job ID"], entry)["Transformation ID"], "press")

    def test_packed_attributes_preserve_delimiters_and_fail_closed_on_ambiguity(self):
        def pack(pairs):
            parts = [str(len(pairs))]
            for k, v in pairs:
                parts.extend([str(len(k)), k, "0", str(len(v)), v, "0.0"])
            return "\\".join([*parts, ""])

        pairs = [("specification_method", "rep_name"), ("irrelevant", "a\\b"),
                 ("name", "Fold Sheets"), ("dir_path", "/")]
        good = pack(pairs)
        self.assertEqual(decode("TRANS", good), {"type": "TRANS", "name": "Fold Sheets", "directory": "/"})
        for blob in (None, "", good[:-1], good + "tail", good.replace("11\\Fold", "2\\Fold"),
                     pack(pairs + [("name", "Different")]), pack(pairs[1:]),
                     pack([("specification_method", "filename"), *pairs[1:]]),
                     pack([*pairs[:-1], ("dir_path", "/Desk/../Elsewhere")]),
                     pack([*pairs[:2], ("name", "${dynamic}"), pairs[-1]])):
            with self.subTest(blob=blob):
                self.assertIsNone(decode("TRANS", blob))
        self.assertIsNone(decode("SUCCESS", good))

    def grouped(self, selection, tuples, **limits):
        form = self.reads[selection]["form"]
        request = prepare_read(selection, environment=self.bindings["target"], row_field=self.id_fields[form],
                               tuples=tuples, used_reads=len(self.calls), **limits)
        return self.run_query(request)

    def test_five_matches_with_two_subjobs_in_one_read_budget(self):
        attempt = self.entry("job_attempt_identity", **{"job row": "blue-root"})
        root, = self.grouped("entry_points", [{"job": attempt["Job Name"]}])
        self.assertEqual(root["Job ID"], attempt["Job ID"])
        entries = self.grouped("entries", [{"job ID": root["Job ID"]}])
        types = {r["JobEntry Type ID"]: r["Name"] for r in self.grouped(
            "entry_type", [{"type ID": r["JobEntry Type ID"]} for r in entries])}

        def selectors(rows):
            kinds = {(r["Job ID"], r["JobEntry ID"]): types[r["JobEntry Type ID"]] for r in rows
                     if types[r["JobEntry Type ID"]] in ("JOB", "TRANS")}
            attrs = self.grouped("attribute_rows", [{"job ID": j, "entry ID": e} for j, e in kinds])
            self.assertCountEqual([(r["Job ID"], r["JobEntry ID"]) for r in attrs], kinds)
            return [(r["Job ID"], decode(kinds[r["Job ID"], r["JobEntry ID"]], r["Attributes String"]))
                    for r in attrs]

        direct = selectors(entries)
        desk, = self.grouped("directory", [{"parent ID": self.root, "segment": "Desk"}])
        lab, = self.grouped("directory", [{"parent ID": desk["Directory ID"], "segment": "Lab"}])
        folders = {"/Desk": desk["Directory ID"], "/Desk/Lab": lab["Directory ID"]}

        def object_keys(target):
            return {"name": target["name"], "directory ID": folders[target["directory"]]}

        jobs = self.grouped("saved_job", [object_keys(t) for _, t in direct if t["type"] == "JOB"])
        nested = selectors(self.grouped("entries", [{"job ID": j["Job ID"]} for j in jobs]))
        targets = [(j, object_keys(t)) for j, t in direct + nested if t["type"] == "TRANS"]
        defs = self.grouped("saved_transformation", [k for _, k in targets])
        ids = {(r["Directory ID"], r["Name"]): r["Transformation ID"] for r in defs}
        paths = [(j, ids[k["directory ID"], k["name"]]) for j, k in targets]
        self.assertCountEqual(paths, [("j1", "press"), ("j1", "mark"), ("j2", "stamp"), ("j4", "bind"), ("j4", "seal")])

        carte = attempt["Carte Object ID"]
        hits = self.grouped("logged_transformation", [{"carte ID": carte, "object ID": r["Transformation ID"],
                                                       "name": r["Name"]} for r in defs])
        exact = self.grouped("verified_transformation_log", [{"carte ID": carte, "object ID": r["Trans ID"],
                             "name": r["Trans Name"], "log row": r["Run Row"]} for r in hits])
        self.assertEqual(exact, hits)
        self.assertCountEqual([r["Trans ID"] for r in exact], [key for _, key in paths])
        sublogs = self.grouped("logged_subjob", [{"carte ID": carte, "object ID": r["Job ID"], "name": r["Name"]}
                                                for r in jobs])
        self.assertCountEqual([r["Job ID"] for r in sublogs], ["j2", "j4"])
        self.assertLessEqual(len(self.calls), 16)

    def test_grouped_queries_preserve_pairs_and_stop_before_dispatch(self):
        pairs = [{"job ID": "j2", "entry ID": "e4"}, {"job ID": "j3", "entry ID": "e1"}]
        self.assertEqual([r["JobEntry Attribute ID"] for r in self.grouped("attribute_rows", pairs)], ["a3"])
        for keys in ([], [{"job ID": "j1"}], [{"job ID": 'j1" OR 1=1', "entry ID": "e1"}]):
            with self.assertRaises(ValueError):
                self.grouped("attribute_rows", keys)
        with self.assertRaises(ValueError):
            self.grouped("attribute_rows", pairs, max_reads=1)
        self.assertEqual(len(self.calls), 1)
        self.calls.extend([{}] * 15)
        with self.assertRaises(ValueError):
            self.grouped("attribute_rows", pairs, max_reads=50, offset=10)
        self.assertEqual(len(self.calls), 16)
