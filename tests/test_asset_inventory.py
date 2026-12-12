"""Exercise the portable selectors against fictional joined records, without a Gateway."""

import re
import unittest
from runpy import run_path

from tests.support.checks import ROOT, bind, check_call, check_scope, read_json


SKILL = "skills/helix-asset-inventory"
counts = run_path(str(ROOT / SKILL / "scripts/count_totals.py"))
observed_total = counts["observed_total"]
covered_total = counts["covered_total"]
DEVICE = "AST:LanternDevice"
TERMINAL = "AST:LanternTerminal"


def matches(row, qualification):
    """Only the conjunctions and typed literals in the fictional selectors."""
    for term in qualification.replace("(", "").replace(")", "").split(" AND "):
        match = re.fullmatch(r"""'([^']+)' (=|>=|<) (?:"([^"]*)"|(-?\d+)|(\$NULL\$))""", term)
        if not match:
            raise ValueError(term)
        name, operator, string, number, null = match.groups()
        value = row[name]
        if null:
            if operator != "=" or value is not None:
                return False
            continue
        expected = int(number) if number is not None else string
        if value is None or (operator == "=" and value != expected):
            return False
        if operator == ">=" and value < expected or operator == "<" and value >= expected:
            return False
    return True


class AssetInventoryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = read_json("tests/fixtures/asset-inventory.json")
        self.assertTrue(self.fixture["synthetic"])
        self.reads = read_json(SKILL + "/references/count-reads.json")
        self.identity = read_json(SKILL + "/references/identity-reads.json")
        f = self.fixture
        core = [dict(zip(f["core_columns"], row), **{"Core Row": i}) for i, row in enumerate(f["core"], 1)]
        attrs = [dict(zip(f["attributes_columns"], row), **{"Attributes Row": i}) for i, row in enumerate(f["attributes"], 1)]
        self.tables = {"Training:Core": core, "Training:Attributes": attrs}
        self.bindings = {}
        for form, layout in f["forms"].items():
            rows = []
            self.tables[form] = rows
            fields = layout["fields"]
            dataset, = [c for c in fields if c["source"] == ["Training:Core", "dataset"]]
            state, = [c for c in fields if c["type"] == "selection" and c["source"][0] == "Training:Attributes"]
            self.bindings[form] = {"target": f["target"], "asset form": form,
                                   "dataset field": dataset["name"], "dataset literal": '"' + f["dataset"] + '"',
                                   "lifecycle field": state["name"], "selection code": state["values"][f["label"]],
                                   "created field": "Created"}
            for ci in core:
                if layout["core_class_filter"] not in (None, ci["class"]):
                    continue
                matching = [a for a in attrs if all(ci[c] == a[k] for c, k in f["join_keys"])]
                if not matching and layout["join"] == "left":
                    matching = [{}]
                for attr in matching:
                    sources = {"Training:Core": ci, "Training:Attributes": attr}
                    row = {"Asset Row": len(rows) + 1, "class": ci["class"], "instance": ci["instance"]}
                    for field in fields:
                        source = field["source"]
                        row[field["name"]] = sources[source[0]].get(source[1]) if source else "Display value"
                    rows.append(row)

    def query(self, args, read_at=None):
        call = {"server": "gateway", "tool": "query_form", "arguments": args}
        check_call(call)
        check_scope(call, environment=self.fixture["target"])
        rows = [r for r in self.tables[args["form"]] if matches(r, args["qualification"])]
        for order in reversed(args.get("sort", [])):
            rows.sort(key=lambda r: r[order["field"]], reverse=order["direction"] == "desc")
        offset, limit = args["offset"], args["limit"]
        entries = [{"values": {k: r[k] for k in args["fields"]}} for r in rows[offset:offset + limit]]
        time = read_at or self.fixture["count_read_at"]
        provenance = {"schema_version": 1, "environment": args["environment"], "read_at": time,
                      "data_read_at": time, "cached": False, "cache_reads": [], "policy_versions": {},
                      "source": {"operation": "query_form", "backend": "arapi", "form": args["form"]}}
        result = {"environment": args["environment"], "form": args["form"], "entries": entries,
                  "offset": offset, "limit": limit, "provenance": provenance}
        if args.get("include_total"):
            result["total"] = len(rows)
        check_call({**call, "response": result})
        return result

    def count_request(self, form, part=None):
        keys = self.bindings[form]
        request = bind(self.reads["count"], keys)
        if part:
            if part.get("null_date"):
                name = "null_date"
            elif part["start"] is None:
                name = "before"
            elif part["end"] is None:
                name = "from"
            else:
                name = "between"
            literals = {k + " literal": '"' + part[k] + '"' for k in ("start", "end") if part.get(k)}
            predicate = bind(self.reads["partition_filters"][name], {**keys, **literals})
            request["qualification"] = "(" + request["qualification"] + ") AND (" + predicate + ")"
        return request

    def test_direct_counts_require_both_predicates_and_the_native_total(self):
        for form, field, total in [(DEVICE, "Lifecycle", 2), (TERMINAL, "Terminal State", 1)]:
            args = self.count_request(form)
            response = self.query(args)
            self.assertEqual(args["fields"], [field])
            self.assertEqual(len(response["entries"]), 1)
            self.assertEqual(observed_total(args, response), total)
        args = self.count_request(DEVICE)
        for single_predicate in args["qualification"].split(" AND "):
            self.assertEqual(self.query({**args, "qualification": single_predicate})["total"], 3)
        empty = {**args, "qualification": args["qualification"].replace('"Training.Asset"', '"Training.Empty"')}
        self.assertEqual(observed_total(empty, self.query(empty)), 0)
        self.assertEqual(self.count_request(TERMINAL)["qualification"],
                         """'Owning Dataset' = "Training.Asset" AND 'Terminal State' = 37""")

    def test_incomplete_or_mismatched_read_never_yields_a_count(self):
        args = self.count_request(DEVICE)
        response = self.query(args)
        missing = response.copy()
        del missing["total"]
        for reply in [None, missing, {"error": "denied"}, {"error": "timeout"},
                      {**response, "total": None}, {**response, "total": False}, {**response, "total": 0},
                      {**response, "environment": "qa"}, {**response, "form": TERMINAL},
                      {**response, "provenance": {**response["provenance"], "environment": "qa"}},
                      {**response, "provenance": {**response["provenance"], "source": {"form": TERMINAL}}}]:
            self.assertIsNone(observed_total(args, reply))

    def test_overlap_uses_the_same_concrete_ci_identity_in_both_views(self):
        per_form = []
        for form in (DEVICE, TERMINAL):
            keys = self.bindings[form]
            args = bind(self.identity["distinct_page"], {**keys, "row field": "Asset Row", "class field": "class",
                        "instance field": "instance", "count qualification": self.count_request(form)["qualification"]})
            keys_seen = []
            for offset in range(3):
                request = {**args, "offset": offset, "limit": 1}
                page = self.query(request)["entries"]
                if not page:
                    break
                row = page[0]["values"]
                keys_seen.append((row[keys["dataset field"]], row["class"], row["instance"]))
            per_form.append(set(keys_seen))
        self.assertEqual([len(group) for group in per_form], [2, 1])
        self.assertEqual(per_form[0] & per_form[1], {("Training.Asset", "Terminal", "one")})
        self.assertEqual(len(set.union(*per_form)), 2)

    def test_missing_attributes_and_explicit_null_are_distinct(self):
        for instance, expected in [("absent-attributes", 0), ("null-lifecycle", 1)]:
            keys = {"target": "dev", "dataset literal": '"Training.Gaps"', "class field": "class",
                    "instance field": "instance", "class literal": '"Terminal"', "instance literal": '"' + instance + '"'}
            def exact(form, row_field, dataset_field, extra):
                args = bind(self.identity["exact_ci"], {**keys, "form": form, "dataset field": dataset_field,
                            "row field": row_field})
                args["fields"].extend(extra)
                return [e["values"] for e in self.query(args)["entries"]]
            core, = exact("Training:Core", "Core Row", "dataset", ["origin", "token"])
            join = " AND ".join(f"""'{right}' = "{core[left]}" """.strip() for left, right in self.fixture["join_keys"])
            args = bind(self.identity["attributes"], {**keys, "attributes form": "Training:Attributes",
                        "verified join predicate": join, "row field": "Attributes Row", "lifecycle field": "device_state"})
            attrs = self.query(args)["entries"]
            self.assertEqual(len(attrs), expected)
            if attrs:
                self.assertIsNone(attrs[0]["values"]["device_state"])
            self.assertEqual(len(exact(DEVICE, "Asset Row", "Data Set Id", ["Lifecycle"])), expected)
            outer, = exact(TERMINAL, "Asset Row", "Owning Dataset", ["Terminal State"])
            self.assertIsNone(outer["Terminal State"])

    def test_partition_timeout_can_be_replaced_once_with_disjoint_children(self):
        base = self.count_request(DEVICE)
        leaves = []
        observed_times = []
        null_total = None
        for part in self.fixture["partitions"]:
            args = self.count_request(DEVICE, part)
            self.assertTrue(args["qualification"].startswith("(" + base["qualification"] + ") AND ("))
            if part.get("outcome") == "timeout":
                self.assertIsNone(observed_total(args, {"error": "timeout"}))
                continue
            response = self.query(args, read_at=self.fixture["partition_read_times"][part["id"]])
            total = observed_total(args, response)
            observed_times.append(response["provenance"]["data_read_at"])
            if part.get("null_date"):
                null_total = total
            else:
                leaves.append((part["start"], part["end"], total))
        self.assertEqual([x[2] for x in leaves], [0, 0, 1, 0])
        self.assertEqual(null_total, 1)
        self.assertEqual((min(observed_times), max(observed_times)), ("2032-07-01T09:01:00Z", "2032-07-01T09:05:00Z"))
        self.assertEqual(covered_total(leaves, None, None, null_total=null_total), observed_total(base, self.query(base)))
        self.assertIsNone(covered_total(leaves, None, None))
        self.assertIsNone(covered_total(leaves, None, None, null_total=null_total, changed=True))
        missing_right = leaves[:2] + leaves[3:]
        denied_right = [*leaves[:2], (*leaves[2][:2], None), leaves[3]]
        parent_again = (leaves[1][0], leaves[2][1], 1)
        for invalid in [missing_right, denied_right, [*leaves[:1], parent_again, *leaves[1:]], leaves[:-1], leaves[1:]]:
            self.assertIsNone(covered_total(invalid, None, None, null_total=null_total))
        start, end = leaves[1][0], leaves[2][1]
        self.assertEqual(covered_total(leaves[1:3], start, end), 1)
        self.assertIsNone(covered_total(leaves[1:3], start, end, null_total=null_total))

    def test_manifest_scopes_the_skill_to_gateway_reads(self):
        manifest = read_json("skills/manifest.json")
        entry, = [e for e in manifest["skills"] if e["name"] == "helix-asset-inventory"]
        self.assertEqual(entry["profile"], "readonly")
        self.assertEqual(entry["operational_tools"]["knowledge"], [])
        self.assertCountEqual(entry["operational_tools"]["gateway"], ["list_targets", "list_form_fields",
                              "get_form_field_definition", "get_form_field_selection_values", "query_form", "get_entry"])
