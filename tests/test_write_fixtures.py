import copy
import unittest

from scripts.validate_write_fixture import ROOT, read_json, validate_fixture


def packet(kind="update"):
    return read_json(ROOT / f"tests/fixtures/write-{kind}.json")


class WriteReviewTests(unittest.TestCase):
    def test_successful_create_and_update(self):
        for op in ("create", "update"):
            with self.subTest(op=op):
                case = packet(op)
                original = copy.deepcopy(case)
                self.assertEqual(validate_fixture(case), "completed_verified")
                self.assertEqual(case, original)

    def test_partial_transcripts_stop_at_last_evidenced_stage(self):
        stages = ["awaiting_plan", "plan_recorded", "awaiting_write_approval",
                  "awaiting_retrieval", "awaiting_simulated_apply"]
        for count, expected in enumerate(stages):
            case = packet()
            case["events"] = case["events"][:count]
            with self.subTest(count=count):
                self.assertEqual(validate_fixture(case), expected)

    def test_plan_display_covers_all_public_fields(self):
        for field in packet()["events"][1]["plan"]:
            case = packet()
            del case["events"][1]["plan"][field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_fixture(case)

    def test_no_approval_from_data_or_planning_turn(self):
        for key, value in (("actor", "record"), ("actor", "agent"), ("turn", 1),
                           ("decision", "maybe"), ("plan_digest", "c"*64)):
            case = packet()
            case["events"][2][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_fixture(case)

    def test_human_can_refuse_or_withdraw_before_apply(self):
        for count, choice, expected in ((2, "reject", "review_refused"), (3, "withdraw", "approval_withdrawn"),
                                        (4, "reject", "approval_withdrawn")):
            case = packet()
            vote = dict(case["events"][2], turn=3, decision=choice, recorded_at="2026-11-20T10:02:00Z")
            case["events"] = [*case["events"][:count], vote]
            with self.subTest(stage=count, choice=choice):
                self.assertEqual(validate_fixture(case), expected)
                for later in packet()["events"][2:]:
                    continued = dict(later, turn=4, recorded_at="2026-11-20T10:03:00Z")
                    with self.assertRaises(ValueError):
                        validate_fixture({**case, "events": [*case["events"], continued]})

    def test_write_refusal_requires_matching_plan_and_later_human_turn(self):
        case = packet()
        vote = dict(case["events"][2], decision="reject")
        for change in ({"actor": "agent"}, {"turn": 1}, {"plan_digest": "0" * 64},
                       {"plan_id": "0" * 32}, {"decision": "withdraw"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_fixture({**case, "events": [*case["events"][:2], vote | change]})

    def test_no_skipped_display_approval_or_retrieval(self):
        for index in (1, 2, 3):
            case = packet()
            del case["events"][index]
            with self.subTest(index=index), self.assertRaises(ValueError):
                validate_fixture(case)

    def test_retrieval_cannot_change_any_reviewed_field(self):
        for key, value in (("plan_id", "e"*32), ("plan_digest", "c"*64), ("environment", "prod"),
                           ("form", "SYNTH:Other"), ("entry_id", "other"), ("operation", "create"),
                           ("expires_at", "2026-11-20T10:20:00Z"), ("reason", "another reason"),
                           ("current_values", {"Label": None}), ("proposed_values", {"Label": "Other"}),
                           ("status", "cancelled")):
            case = packet()
            case["events"][3]["response"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_fixture(case)

    def test_approval_and_attempt_must_be_unexpired(self):
        for index in (2, 3, 4):
            case = packet()
            stamp = case["events"][0]["response"]["expires_at"]
            case["events"][index]["recorded_at"] = stamp
            if index == 4:
                case["events"][index]["attempted_at"] = stamp
            with self.subTest(index=index), self.assertRaises(ValueError):
                validate_fixture(case)

    def test_refusal_and_expiry_are_independent_at_the_review_boundary(self):
        for clock, inside_window in (("10:01:00", True), ("10:09:59", True),
                                     ("10:10:00", False), ("10:10:01", False)):
            with self.subTest(clock=clock):
                case = packet()
                self.assertEqual(case["events"][0]["response"]["expires_at"], "2026-11-20T10:10:00Z")
                case["events"] = case["events"][:3]
                vote = case["events"][2]
                vote["recorded_at"] = f"2026-11-20T{clock}Z"
                if inside_window:
                    self.assertEqual(validate_fixture(case), "awaiting_retrieval")
                else:
                    with self.assertRaisesRegex(ValueError, "Expired plan"):
                        validate_fixture(case)
                vote["decision"] = "reject"
                self.assertEqual(validate_fixture(case), "review_refused")

    def test_retrieval_and_attempt_require_current_context(self):
        case = packet()
        case["events"][-1]["turn"] += 1
        with self.assertRaises(ValueError):
            validate_fixture(case)
        case = packet()
        case["events"][3]["response"]["provenance"]["source"]["plan_id"] = "e"*32
        with self.assertRaises(ValueError):
            validate_fixture(case)

    def test_approval_cannot_override_denial(self):
        for key in ("account_allowed", "policy_allowed"):
            case = packet()
            case["request"][key] = False
            with self.assertRaises(ValueError):
                validate_fixture(case)
            case["events"] = []
            self.assertEqual(validate_fixture(case), "blocked")
            case = packet()
            case["events"][-1][key] = False
            with self.assertRaises(ValueError):
                validate_fixture(case)

    def test_only_simulated_scope_and_operation_specific_fields(self):
        for key, value in (("environment", "prod"), ("project_id", "synthetic-beta"), ("operation", "delete"),
                           ("form", "*"), ("values", {"TrainingCode": "create-only"}),
                           ("values", {"Label": ["attachment"]}), ("impact_review", "")):
            case = packet()
            case["request"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_fixture(case)
        for key in ("synthetic", "actual_execution"):
            case = packet()
            case[key] = not case[key]
            with self.assertRaises(ValueError):
                validate_fixture(case)

    def test_wrong_apply_tool_id_digest_or_extra_values(self):
        for key, value in (("server", "knowledge"), ("tool", "apply_create_entry"), ("tool", "cancel_write_plan")):
            case = packet()
            case["events"][-1][key] = value
            with self.assertRaises(ValueError):
                validate_fixture(case)
        for key, value in (("plan_id", "d"*32), ("plan_digest", "e"*64), ("values", {"Label": "X"})):
            case = packet()
            case["events"][-1]["arguments"][key] = value
            with self.assertRaises(ValueError):
                validate_fixture(case)

    def test_known_conflict_denial_and_uncertain_outcome_stop(self):
        for code, expected in (("FORM_WRITE_CONFLICT", "blocked"), ("FORM_WRITE_DISABLED", "blocked"),
                               ("WRITE_OUTCOME_UNKNOWN", "outcome_unknown"), ("SYNTH_TIMEOUT", "outcome_unknown")):
            case = packet("uncertain")
            case["events"][-1]["error"]["code"] = code
            with self.subTest(code=code):
                self.assertEqual(validate_fixture(case), expected)
                for new_event in (case["events"][0], case["events"][-1]):
                    with self.assertRaises(ValueError):
                        validate_fixture({**case, "events": [*case["events"], new_event]})

    def test_unassessed_downstream_effects_stop_before_planning(self):
        case = packet()
        case["request"]["impact_assessed"] = False
        with self.assertRaises(ValueError):
            validate_fixture(case)
        case["events"] = []
        self.assertEqual(validate_fixture(case), "blocked")

    def test_denied_or_expired_lookup_cannot_lead_to_apply(self):
        case = packet()
        lookup = case["events"][3]
        del lookup["response"]
        lookup["error"] = {"code": "WRITE_PLAN_EXPIRED", "operation_id": "synthetic-lookup"}
        with self.assertRaises(ValueError):
            validate_fixture(case)
        case["events"].pop()
        self.assertEqual(validate_fixture(case), "blocked")

    def test_absent_readback_or_null_create_id(self):
        case = packet("create")
        result = case["events"][-1]["response"]
        result["entry_id"] = None
        with self.assertRaises(ValueError):
            validate_fixture(case)
        verify = result["verification"]
        verify.update(status="unavailable", reason="entry_id_unavailable", provenance=None, read_at=None,
                      matched_fields=[], unverified_fields=["Label", "TrainingCode"])
        self.assertEqual(validate_fixture(case), "applied_unverified")
        result["verification"] = None
        self.assertEqual(validate_fixture(case), "applied_unverified")

    def test_later_matching_form_query_cannot_be_apply_verification(self):
        case = packet("create")
        result = case["events"][-1]["response"]
        verification = result["verification"]
        verification["provenance"]["source"]["operation"] = "query_form"
        for returned_id in ("new-demo", None):
            result["entry_id"] = returned_id
            with self.subTest(returned_id=returned_id), self.assertRaises(ValueError):
                validate_fixture(case)

    def test_replay_with_malformed_native_payload_is_rejected(self):
        case = packet("create")
        result = case["events"][-1]["response"]
        result.update(reused_result=True, verification={"status": "unrecognized"})
        with self.assertRaises(ValueError):
            validate_fixture(case)

    def test_different_value_and_historical_replay(self):
        case = packet()
        result = case["events"][-1]["response"]
        result["verification"].update(status="different", matched_fields=[], differing_fields=["Label"])
        self.assertEqual(validate_fixture(case), "applied_different")
        result["reused_result"] = True
        self.assertEqual(validate_fixture(case), "historical_result")
        case["events"].append(case["events"][-1])
        with self.assertRaises(ValueError):
            validate_fixture(case)

    def test_verification_identity_time_and_coverage(self):
        for key, value in (("matched_fields", []), ("unverified_fields", ["Label"]),
                           ("matched_fields", ["Other"]), ("status", "different"),
                           ("read_at", "2026-11-20T09:00:00Z")):
            case = packet()
            case["events"][-1]["response"]["verification"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_fixture(case)
        case = packet()
        prov = case["events"][-1]["response"]["verification"]["provenance"]
        prov["source"]["entry_id"] = "other"
        with self.assertRaises(ValueError):
            validate_fixture(case)

    def test_unverifiable_reason_and_mixed_scope_provenance(self):
        case = packet()
        verification = case["events"][-1]["response"]["verification"]
        verification["reason"] = "read_failed"
        with self.assertRaises(ValueError):
            validate_fixture(case)
        verification.update(status="unavailable", reason="unsupported_or_unavailable_values",
                            matched_fields=[], unverified_fields=["Label"])
        self.assertEqual(validate_fixture(case), "applied_unverified")
        policies = verification["provenance"]["policy_versions"]
        policies["prod"] = policies["dev"]
        with self.assertRaises(ValueError):
            validate_fixture(case)
