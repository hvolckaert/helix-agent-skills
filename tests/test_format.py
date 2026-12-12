import tempfile
import unittest
from pathlib import Path

from scripts.validate_skills import parse_skill, validate_skill
from tests.support.checks import ROOT


class FormatTests(unittest.TestCase):
    def test_standard_multiline_description(self):
        header, _ = parse_skill('---\nname: test-skill\ndescription: >-\n  A real\n  description.\nmetadata:\n  phase: "0"\n---\n# Body', "test-skill")
        self.assertEqual(header["description"], "A real description.")

    def test_invalid_names_and_directory_mismatch(self):
        for name in ("Bad", "bad--name", "-bad", "bad-", "a" * 65, "bad_name"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse_skill(f"---\nname: {name}\ndescription: valid\n---\nbody", name)
        with self.assertRaises(ValueError):
            parse_skill("---\nname: good\ndescription: valid\n---\nbody", "different")

    def test_duplicate_yaml_unsafe_tags_and_invalid_metadata(self):
        for extra in ('name: duplicate', 'metadata:\n  phase: 0', 'metadata: []', 'description: !!python/object/apply:os.system [echo unsafe]', 'unknown: true'):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                parse_skill(f"---\nname: test-skill\ndescription: valid\n{extra}\n---\nbody", "test-skill")

    def test_empty_oversized_or_non_string_description(self):
        for description in ('""', '123', '"' + 'a' * 1025 + '"'):
            with self.subTest(description=description[:20]), self.assertRaises(ValueError):
                parse_skill(f"---\nname: test-skill\ndescription: {description}\n---\nbody", "test-skill")

    def test_missing_frontmatter_or_body(self):
        for text in ("# Body", "---\nname: test-skill", "---\nname: test-skill\ndescription: valid\n---"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_skill(text, "test-skill")

    def test_local_references_cannot_escape_skill(self):
        path = ROOT / "skills/helix-context-preflight/SKILL.md"
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / path.parent.name / "SKILL.md"
            target.parent.mkdir()
            target.write_text(path.read_text(encoding="utf-8") + "\n[escape](../outside.md)\n", encoding="utf-8")
            self.assertTrue(any("Reference must exist inside" in e for e in validate_skill(target)))
