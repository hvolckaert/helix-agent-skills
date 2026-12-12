import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.install_agent_skills import ROOT, bundle_digest, manage, operational_names


class PortableInstallTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.library = ROOT / "skills"
        self.manifest = json.loads((ROOT / "skills/manifest.json").read_text())
        self.names = operational_names(self.manifest)
        self.dest = self.root / "client" / "skills"

    def run_action(self, action, source=None, version="test revision"):
        return manage(action, self.dest, source or self.library, self.manifest, version)

    def test_same_complete_files_in_every_layout(self):
        self.assertEqual(len(self.names), 13)
        self.assertCountEqual(self.names, [p.parent.name for p in self.library.glob("*/SKILL.md")])
        digest = bundle_digest(self.library, self.names)
        for layout in (".openclaw/skills", ".agents/skills", ".claude/skills"):
            with self.subTest(layout=layout):
                destination = self.root / layout
                manage("install", destination, self.library, self.manifest, "test revision")
                self.assertEqual(bundle_digest(destination, self.names), digest)
        self.run_action("install")
        self.assertEqual(bundle_digest(self.dest, self.names), digest)
        self.assertIn(digest, self.run_action("status"))
        self.run_action("rollback")
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_upgrade_and_rollback_from_eleven_and_twelve_skills(self):
        for additions in ({"helix-asset-inventory"}, {"helix-asset-inventory", "helix-atrium-integrator-diagnostics"}):
            with self.subTest(additions=additions):
                previous = json.loads(json.dumps(self.manifest))
                previous["skills"] = [row for row in previous["skills"] if row["name"] not in additions]
                readonly = previous["operational_profiles"]["dev-readonly"]
                previous["operational_profiles"]["dev-readonly"] = [name for name in readonly if name not in additions]
                old_names = operational_names(previous)
                self.assertEqual(len(old_names), 13 - len(additions))
                dest = self.root / str(len(old_names)) / "skills"
                manage("install", dest, self.library, previous, "previous revision")
                original = bundle_digest(dest, old_names)
                manage("install", dest, self.library, self.manifest, "new revision")
                self.assertCountEqual((p.name for p in dest.iterdir()), self.names)
                manage("rollback", dest, self.library, self.manifest, "new revision")
                self.assertCountEqual((p.name for p in dest.iterdir()), old_names)
                self.assertEqual(bundle_digest(dest, old_names), original)

    def test_update_and_rollback_preserve_prior_contents_and_other_skills(self):
        own = self.dest / self.names[0] / "local.txt"
        own.parent.mkdir(parents=True)
        own.write_text("pre-existing manual installation")
        other = self.dest / "other-skill" / "SKILL.md"
        other.parent.mkdir()
        other.write_text("unrelated")
        self.run_action("install")
        self.assertIn("Already matches", self.run_action("install"))
        other.write_text("updated independently")
        self.run_action("rollback")
        self.assertEqual(own.read_text(), "pre-existing manual installation")
        self.assertEqual(other.read_text(), "updated independently")
        self.assertEqual({p.name for p in self.dest.iterdir()}, {self.names[0], "other-skill"})

    def test_new_revision_with_identical_files_preserves_rollback_point(self):
        self.run_action("install", version="first")
        self.assertIn("Already matches", self.run_action("install", version="second"))
        self.assertIn("second", self.run_action("status"))
        self.run_action("rollback")
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_link_in_existing_skill_is_refused_before_replacement(self):
        self.dest.mkdir(parents=True)
        other = self.root / "unrelated"
        other.mkdir()
        (self.dest / self.names[0]).symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "regular skill directory"):
            self.run_action("install")
        self.assertTrue((self.dest / self.names[0]).is_symlink())
        self.assertEqual(list(other.iterdir()), [])

    def test_partial_update_recovers_originals(self):
        self.run_action("install")
        marker = self.dest / self.names[0] / "local.txt"
        marker.write_text("prior custom file")
        old_digest = bundle_digest(self.dest, self.names)
        rename = Path.rename
        def fail_once(path, target):
            if path.parent.name == "next" and target == self.dest / self.names[1]:
                raise OSError("interrupted switch")
            return rename(path, target)
        with patch.object(Path, "rename", fail_once), self.assertRaisesRegex(OSError, "interrupted"):
            self.run_action("install")
        self.assertEqual(bundle_digest(self.dest, self.names), old_digest)
        self.assertEqual(marker.read_text(), "prior custom file")

    def test_corrupt_backup_cannot_be_restored(self):
        self.run_action("install")
        (self.dest / self.names[0] / "local.txt").write_text("local")
        self.run_action("install")
        state = self.dest.parent / ".skills-helix-install"
        record = json.loads((state / "current.json").read_text())
        (state / record["snapshot"] / "previous" / self.names[0] / "local.txt").unlink()
        with self.assertRaisesRegex(ValueError, "snapshot has changed"):
            self.run_action("rollback")
        self.assertEqual(bundle_digest(self.dest, self.names), bundle_digest(self.library, self.names))

    def test_cli_uses_only_committed_files_and_restores_previous_revision(self):
        import shutil
        import sys
        repo = self.root / "checkout"
        for name in ("scripts", "skills"):
            shutil.copytree(ROOT / name, repo / name)
        def git(*args):
            subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
        def cli(action):
            return subprocess.check_output([sys.executable, "-m", "scripts.install_agent_skills",
                                            action, str(self.dest)], cwd=repo, text=True)
        git("init", "--quiet")
        git("add", "scripts", "skills")
        def commit():
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "-qm", "Fictional bundle")
        commit()
        cli("install")
        first = cli("status")
        field = Path(self.names[0]) / "references" / "scope.md"
        changed = repo / "skills" / field
        changed.write_text(changed.read_text() + "\nFictional update.\n")
        git("add", str(changed))
        commit()
        extra = changed.parent / "scratch.txt"
        extra.write_text("local file outside the bundle")
        cli("install")
        self.assertNotEqual(cli("status"), first)
        self.assertFalse((self.dest / field.parent / extra.name).exists())
        self.assertEqual((self.dest / field).read_bytes(), changed.read_bytes())
        cli("rollback")
        self.assertEqual(cli("status"), first)
