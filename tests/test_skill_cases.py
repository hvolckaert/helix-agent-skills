import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.validate_skills import ROOT, validate_skill


class SkillCaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.library = self.root / "skills"
        self.name = "helix-reconciliation-diagnostics"
        self.folder = shutil.copytree(ROOT / "skills" / self.name, self.library / self.name)
        self.path = self.folder / "tests/cases.json"
        self.original = self.path.read_bytes()
        self.assertEqual(self.check(), [])

    def check(self):
        return validate_skill(self.folder / "SKILL.md")

    def write(self, data):
        self.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return self.check()

    def test_all_original_scenarios_are_valid_and_unchanged(self):
        for skill in (ROOT / "skills").glob("*/SKILL.md"):
            with self.subTest(skill=skill):
                cases = skill.parent / "tests/cases.json"
                before = cases.read_bytes()
                self.assertEqual(validate_skill(skill), [])
                self.assertEqual(cases.read_bytes(), before)

    def test_missing_blank_and_non_string_text(self):
        for field in ("prompt", "expected"):
            for value in (..., "", "  ", "\t\n", None, 1, False, [], {"text": "hidden"}):
                with self.subTest(field=field, value=value):
                    data = json.loads(self.original)
                    row = data["cases"][0]
                    if value is ...:
                        del row[field]
                    else:
                        row[field] = value
                    errors = self.write(data)
                    self.assertEqual(len(errors), 1)
                    self.assertIn(f"{self.path}: cases[0].{field}", errors[0])

    def test_whitespace_and_unicode_are_preserved(self):
        data = json.loads(self.original)
        data["cases"][0]["prompt"] = "  Read Δ\nand Ω.\t"
        self.assertEqual(self.write(data), [])
        self.assertEqual(json.loads(self.path.read_bytes()), data)

    def test_historical_answer_key_cannot_replace_an_operational_answer(self):
        data = json.loads(self.original)
        row = data["cases"][0]
        row["expected_future"] = row.pop("expected")
        self.assertIn("cases[0].expected ", self.write(data)[0])

    def test_invalid_file_or_root(self):
        self.path.unlink()
        self.assertEqual(self.check(), [f"{self.path}: missing case file"])
        for raw in (b'{"hidden":', b"\xff", b"[]"):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                errors = self.check()
                self.assertEqual(len(errors), 1)
                self.assertIn(str(self.path), errors[0])
                self.assertNotIn("hidden", errors[0])

    def test_invalid_metadata_and_cases(self):
        for field, values in (("skill", ["other"]), ("synthetic", [False, 1, "true"]),
                              ("cases", [[], {}, None])):
            for value in [*values, ...]:
                with self.subTest(field=field, value=value):
                    data = json.loads(self.original)
                    if value is ...:
                        del data[field]
                    else:
                        data[field] = value
                    self.assertIn(f": {field} ", self.write(data)[0])

    def test_categories_and_coverage(self):
        for value in (..., "unknown", [], {}, None):
            with self.subTest(value=value):
                data = json.loads(self.original)
                row = data["cases"][0]
                if value is ...:
                    del row["category"]
                else:
                    row["category"] = value
                self.assertIn("cases[0].category", self.write(data)[0])
        data = json.loads(self.original)
        data["cases"] = [row for row in data["cases"] if row["category"] != "security"]
        self.assertIn("missing category security", self.write(data)[0])

    def test_multiple_errors_are_ordered_and_redacted(self):
        data = json.loads(self.original)
        data["cases"][0]["prompt"] = ["hidden"]
        data["cases"][1] = None
        data["cases"][2]["expected"] = {"hidden": True}
        errors = self.write(data)
        self.assertEqual(errors, self.check())
        self.assertNotIn("hidden", str(errors))
        for error, field in zip(errors, ("cases[0].prompt", "cases[1] ", "cases[2].expected"), strict=True):
            self.assertIn(field, error)

    def test_cli_and_ci_stop_on_last_case_in_second_skill(self):
        other = ROOT / "skills/helix-technical-documenter"
        folder = shutil.copytree(other, self.library / other.name)
        shutil.copytree(ROOT / "scripts", self.root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))

        def run(*args):
            return subprocess.run([sys.executable, "-m", *args], cwd=self.root, capture_output=True, text=True)

        self.assertEqual(run("scripts.validate_skills").returncode, 0)
        path = folder / "tests/cases.json"
        data = json.loads(path.read_bytes())
        data["cases"][-1]["expected"] = ""
        path.write_text(json.dumps(data), encoding="utf-8")
        for args in (("scripts.validate_skills", str(folder)), ("scripts.validate_skills",), ("scripts.ci",)):
            with self.subTest(args=args):
                result = run(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(f"{path}: cases[{len(data['cases']) - 1}].expected", result.stdout)
