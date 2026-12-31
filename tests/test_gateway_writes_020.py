import copy
import unittest

from jsonschema import Draft202012Validator, ValidationError

from scripts.validate_write_fixture import validate_fixture, write_response_schema
from tests.support.checks import CATALOGS, read_json, validate


def clear_case():
    return read_json("tests/fixtures/write-clear.json")


def check(packet):
    return validate_fixture(packet, gateway_version="0.20.0")


def plans(packet):
    plan, display, _, lookup, _ = packet["events"]
    return plan["response"], display["plan"], lookup["response"]


class GatewayWriteContractTests(unittest.TestCase):
    pin = read_json("contracts/servers.lock.json")["operational_extensions"]["gateway_writes"]
    snapshot = read_json("contracts/" + pin["contract"])

    def test_pinned_output_models_and_legacy_transcripts(self):
        for key in ("tag", "commit"):
            self.assertEqual(self.snapshot[key], self.pin[key])
        self.assertEqual(self.snapshot["tag"], "v0.20.0")
        old = read_json("contracts/gateway-write-responses.json")
        self.assertEqual(set(self.snapshot["model_by_tool"]), set(old["model_by_tool"]) |
                         {"cmdb_plan_create_ci", "cmdb_plan_create_relationship"})
        for tool in self.snapshot["model_by_tool"]:
            Draft202012Validator.check_schema(write_response_schema(self.snapshot, tool))
        for op in ("create", "update"):
            case = read_json(f"tests/fixtures/write-{op}.json")
            self.assertEqual(validate_fixture(case), "completed_verified")
            for plan in plans(case):
                plan.update(create_backend=None, instance_id=None, precondition=None if op == "create" else "1795168200")
            case["events"][-1]["response"].update(create_backend=None, instance_id=None)
            self.assertEqual(check(case), "completed_verified")
            with self.assertRaises(ValueError):
                validate_fixture(case)
            cancelled = dict(plans(case)[0], status="cancelled")
            validate(write_response_schema(self.snapshot, "cancel_write_plan"), cancelled)

    def test_scalar_null_is_explicit_and_versioned(self):
        args = clear_case()["events"][0]["arguments"]
        validate(self.snapshot["update_input_schema"], args)
        for op in ("update", "create"):
            old = CATALOGS["gateway"][f"plan_{op}_entry"]["input_schema"]
            if op == "create":
                del args["entry_id"]
            with self.assertRaises(ValidationError):
                validate(old, args)
            for value in ("", "NULL", False, 0, 1.5):
                validate(old, {**args, "values": {"Label": value}})

    def test_cmdb_create_and_apply_have_distinct_native_identity_fields(self):
        create = read_json("tests/fixtures/write-create.json")
        for tool, class_name in (("cmdb_plan_create_ci", "BMC_ComputerSystem"),
                                 ("cmdb_plan_create_relationship", "BMC_Dependency")):
            plan = dict(plans(create)[0], form="BMC.CORE:" + class_name, create_backend="cmdb_sdk",
                        instance_id=None, precondition=None, proposed_values={"InstanceId": "sample-ci"})
            schema = write_response_schema(self.snapshot, tool)
            validate(schema, plan)
            with self.assertRaises(ValidationError):
                validate(schema, {**plan, "create_backend": "other"})
            result = dict(create["events"][-1]["response"], create_backend="cmdb_sdk", form=plan["form"],
                          instance_id="sample-ci", verification=None)
            applied = write_response_schema(self.snapshot, "apply_create_entry")
            validate(applied, result)
            with self.assertRaises(ValidationError):
                validate(applied, {**result, "instance_id": 1})
            with self.assertRaises(ValidationError):
                validate(applied, {**result, "precondition": "1795168200"})

    def test_single_optional_char_clear_preserves_exact_values(self):
        case = clear_case()
        original = copy.deepcopy(case)
        self.assertEqual(check(case), "completed_verified")
        self.assertEqual(case, original)
        with self.assertRaises(ValueError):
            validate_fixture(case)
        for value in ("", "NULL", "null", False, 0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                changed = clear_case()
                plans(changed)[2]["proposed_values"]["Label"] = value
                check(changed)

    def test_clear_requires_original_string_and_token(self):
        for field, value in (("current_values", {"Label": None}), ("current_values", {"Label": 0}),
                             ("precondition", None), ("precondition", " "), ("precondition", 123),
                             ("create_backend", "cmdb_sdk"), ("instance_id", "other")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                case = clear_case()
                for plan in plans(case):
                    plan[field] = value
                check(case)

    def test_every_extension_is_bound_to_the_display_and_lookup(self):
        for index in (1, 2):
            for field in ("precondition", "instance_id", "create_backend"):
                with self.subTest(index=index, field=field), self.assertRaises(ValueError):
                    case = clear_case()
                    del plans(case)[index][field]
                    check(case)
            for patch in ({"precondition": "1795168201"}, {"current_values": {"Label": "Waiting"}}):
                with self.subTest(index=index, patch=patch), self.assertRaises(ValueError):
                    case = clear_case()
                    plans(case)[index].update(patch)
                    check(case)

    def test_create_and_mixed_clears_stop_before_planning(self):
        for op, values in (("create", {"Label": None}), ("update", {"Label": None, "TrainingCode": "A"})):
            with self.subTest(op=op), self.assertRaises(ValueError):
                case = read_json(f"tests/fixtures/write-{op}.json")
                case["request"]["values"] = values
                case["events"] = []
                check(case)

    def test_missing_or_different_native_verification_is_unknown_without_retry(self):
        for status in ("missing", "different"):
            case = clear_case()
            result = case["events"][-1]["response"]
            if status == "missing":
                result["verification"] = None
            else:
                result["verification"].update(status="different", matched_fields=[], differing_fields=["Label"])
            self.assertEqual(check(case), "outcome_unknown")
            case["events"].append(case["events"][-1])
            with self.assertRaises(ValueError):
                check(case)
