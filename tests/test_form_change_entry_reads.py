"""Exercise the portable skill's Gateway requests against fictional AR forms."""

import re
import unittest

from tests.support.checks import check_call, check_scope, read_json


class FormChangeEntryReadTests(unittest.TestCase):
    examples = read_json("skills/helix-controlled-form-change/references/entry-reads.json")

    def request(self, tool, bindings):
        def bind(value):
            if isinstance(value, str):
                return re.sub(r"<([^<>]+)>", lambda match: bindings[match[1]], value)
            if isinstance(value, list):
                return [bind(item) for item in value]
            return value

        args = {key: bind(value) for key, value in self.examples[tool].items()}
        call = {"server": "gateway", "tool": tool, "arguments": args}
        check_call(call)
        check_scope(call, environment=bindings["target"])
        return args

    def test_field_one_controls_both_projection_and_qualification_for_each_form_and_target(self):
        catalogs = {
            ("dev", "Training:Choices"): {99: "Request ID", 1: "Choice Key"},
            ("dev", "Training:Requests"): {99: "Choice Key", 1: "Request ID"},
            ("qa", "Training:Choices"): {99: "Choice Key", 1: "Local Key"},
        }
        for (target, form), catalog in catalogs.items():
            with self.subTest(target=target, form=form):
                bindings = {"target": target, "form": form, "native entry ID": "00017"}
                definition = self.request("get_form_field_definition", bindings)
                selected = catalogs[definition["environment"], definition["form"]][definition["field_id"]]
                query = self.request("query_form", {**bindings, "field.name": selected})
                self.assertEqual((query["environment"], query["form"]), (target, form))
                predicate = re.fullmatch("'([^']+)' = \"([^\"]+)\"", query["qualification"])
                self.assertIsNotNone(predicate)
                field, value = predicate.groups()
                rows = [{catalog[1]: "00017", catalog[99]: "00023"},
                        {catalog[1]: "00023", catalog[99]: "00017"}]
                matches = [row for row in rows if row[field] == value][:query["limit"]]
                self.assertEqual(matches, [rows[0]])
                self.assertEqual([{key: row[key] for key in query["fields"]} for row in matches],
                                 [{catalog[1]: "00017"}])

    def test_known_native_id_needs_no_form_id_label(self):
        for native_id in ("00017", "00017|00021"):
            with self.subTest(native_id=native_id):
                args = self.request("get_entry", {"target": "dev", "form": "Training:Link",
                                    "native entry ID": native_id, "requested field": "Label"})
                self.assertEqual(args, {"environment": "dev", "form": "Training:Link",
                                        "entry_id": native_id, "fields": ["Label"]})
