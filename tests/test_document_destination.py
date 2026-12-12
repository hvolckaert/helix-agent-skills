import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import check_document_destination as handoff


@unittest.skipUnless(os.name == "posix", "Local destination qualifications use POSIX modes")
class DocumentDestinationTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.base = Path(workspace.name).resolve()
        self.review = self.base / "review"
        self.watch = self.base / "watch"
        self.repo = self.base / "source"
        for directory in (self.review, self.watch, self.repo):
            directory.mkdir(mode=0o700)
        self.candidate = self.review / "draft.md"
        self.enterContext(patch.object(handoff, "REPOSITORY", self.repo))

    def test_private_new_file_is_checked_without_writing(self):
        self.assertEqual(handoff.check_destination(self.candidate, [self.watch]), self.candidate)
        self.assertEqual(list(self.review.iterdir()), [])

    def test_explicit_empty_watched_inventory(self):
        self.assertEqual(handoff.check_destination(self.candidate, []), self.candidate)
        with self.assertRaises(ValueError):
            handoff.check_destination(self.repo / "draft.md", [])

    def test_boundary_uses_complete_supplied_roots_and_components(self):
        for root in (self.repo, self.watch):
            with self.subTest(root=root), self.assertRaises(ValueError):
                handoff.check_destination(root / "draft.md", [self.review, self.watch])
        sibling = self.base / "watch-reviews"
        sibling.mkdir(mode=0o700)
        handoff.check_destination(sibling / "draft.md", [self.watch])

    def test_missing_or_ambiguous_paths_are_rejected(self):
        cases = [(self.candidate, None), (self.candidate, [self.base / "missing"]),
                 (self.candidate, [Path("relative")]), (Path("draft.md"), [self.watch]),
                 (self.review / ".." / "review" / "draft.md", [self.watch]),
                 (self.review / "absent" / "draft.md", [self.watch]),
                 (self.review / "draft.txt", [self.watch])]
        for candidate, roots in cases:
            with self.subTest(candidate=candidate, roots=roots), self.assertRaises((ValueError, FileNotFoundError)):
                handoff.check_destination(candidate, roots)

    def test_alias_into_or_out_of_protected_directory_is_rejected(self):
        for src, dest in ((self.review / "in", self.watch), (self.watch / "out", self.review)):
            src.symlink_to(dest, target_is_directory=True)
            with self.subTest(src=src), self.assertRaises(ValueError):
                handoff.check_destination(src / "draft.md", [self.watch])
        alias = self.base / "watch-alias"
        alias.symlink_to(self.watch, target_is_directory=True)
        with self.assertRaises(ValueError):
            handoff.check_destination(self.watch / "draft.md", [alias])

    def test_existing_file_and_broken_symlink_are_never_overwritten(self):
        self.candidate.write_text("fictional prior draft", encoding="utf-8")
        with self.assertRaises(ValueError):
            handoff.check_destination(self.candidate, [self.watch])
        self.assertEqual(self.candidate.read_text(), "fictional prior draft")
        dangling = self.review / "missing.md"
        dangling.symlink_to(self.watch / "absent")
        with self.assertRaises(ValueError):
            handoff.check_destination(dangling, [self.watch])
        self.assertTrue(dangling.is_symlink())

    def test_permissions_and_owner_are_checked(self):
        self.review.chmod(0o750)
        with self.assertRaises(ValueError):
            handoff.check_destination(self.candidate, [self.watch])
        self.review.chmod(0o700)
        with patch.object(os, "geteuid", return_value=self.review.stat().st_uid + 1):
            with self.assertRaises(ValueError):
                handoff.check_destination(self.candidate, [self.watch])
