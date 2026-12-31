import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.compare_contracts import compare, load_catalog
from tests.support.checks import ROOT, read_json


class ContractComparisonTests(unittest.TestCase):
    def setUp(self):
        self.base = read_json("contracts/gateway.tools.json")["tools"]
        self.candidate = copy.deepcopy(self.base)
        self.query = self.candidate["query_form"]["input_schema"]

    def changes(self):
        return list(compare(self.base, self.candidate))

    def test_gateway_extension_must_be_disjoint(self):
        gateway = ROOT / "contracts/gateway.tools.json"
        cmdb = ROOT / "contracts/gateway-cmdb.tools.json"
        combined = load_catalog([gateway, cmdb])
        self.assertEqual(combined.keys(), self.base.keys() | read_json(cmdb)["tools"].keys())
        with self.assertRaisesRegex(ValueError, "duplicate tool"):
            load_catalog([gateway, cmdb, gateway])

    def test_required_is_unordered_and_property_names_are_significant(self):
        self.query["required"].reverse()
        self.query["properties"] = dict(reversed(self.query["properties"].items()))
        self.assertEqual(self.changes(), [])
        self.query["properties"]["description"] = {"type": "string"}
        self.query["required"].append("offset")
        del self.candidate["get_entry"]
        self.assertEqual(self.changes(), [
            "RISK get_entry removed",
            "RISK query_form.input_schema.required.offset added",
            "REVIEW query_form.input_schema.properties.description added",
        ])

    def test_nested_types_enums_and_defaults(self):
        properties = self.query["properties"]
        properties["fields"]["items"]["type"] = "integer"
        properties["environment"]["enum"].remove("dev")
        properties["include_total"]["default"] = 0
        self.assertEqual(self.changes(), [
            "RISK query_form.input_schema.properties.environment.enum changed",
            "RISK query_form.input_schema.properties.fields.items.type changed",
            "REVIEW query_form.input_schema.properties.include_total.default changed",
        ])

    def test_local_definition_constraint_and_optional_response(self):
        self.base = read_json("contracts/gateway-cmdb.tools.json")["tools"]
        self.candidate = copy.deepcopy(self.base)
        tool = self.candidate["cmdb_get_instance"]
        reference = tool["input_schema"]["$defs"]["InstanceReference"]
        reference["properties"]["dataset_id"]["pattern"] = "^sample$"
        tool["output_schema"]["properties"]["sample"] = {"type": ["string", "null"]}
        self.assertEqual(self.changes(), [
            "REVIEW cmdb_get_instance.input_schema.$defs.InstanceReference.properties.dataset_id.pattern changed",
            "REVIEW cmdb_get_instance.output_schema.properties.sample added",
        ])

    def test_wider_plan_values_need_review_in_both_directions(self):
        values = {"additionalProperties": {"anyOf": [{"type": "string"}]}}
        self.base = {"plan_update_entry": {
            "input_schema": {"properties": {"values": values}},
            "output_schema": {"properties": {"proposed_values": copy.deepcopy(values)}},
        }}
        self.candidate = copy.deepcopy(self.base)
        for field, key in (("input_schema", "values"), ("output_schema", "proposed_values")):
            schema = self.candidate["plan_update_entry"][field]
            schema["properties"][key]["additionalProperties"]["anyOf"].append({"type": "null"})
        self.assertEqual(self.changes(), [
            "REVIEW plan_update_entry.input_schema.properties.values.additionalProperties.anyOf branch count changed",
            "RISK plan_update_entry.output_schema.properties.proposed_values.additionalProperties.anyOf branch count changed",
        ])

    def test_cli_returns_nonzero_on_changes_or_invalid_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "candidate.json"
            for tools, status in ((self.base, 0), ({"query_form": self.base["query_form"]}, 1), ({}, 2)):
                with self.subTest(status=status):
                    path.write_text(json.dumps({"tools": tools}), encoding="utf-8")
                    result = subprocess.run(
                        [sys.executable, "-m", "scripts.compare_contracts",
                         "--baseline", "contracts/gateway.tools.json", "--candidate", str(path)],
                        cwd=ROOT, capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, status, result.stderr)
