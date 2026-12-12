"""Check the self-contained operational distribution and its offline validation job."""

import json
import re
import unittest
from urllib.parse import unquote, urlsplit

import yaml

from scripts.install_agent_skills import ROOT, operational_names
from scripts.validate_skills import parse_skill, validate_skill


def load_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class BundleTests(unittest.TestCase):
    def test_manifest_matches_procedures_and_pinned_tools(self):
        manifest = load_json("skills/manifest.json")
        names = operational_names(manifest)
        self.assertEqual(len(names), 13)
        self.assertCountEqual(names, [p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")])
        gateway = set(load_json("contracts/gateway.tools.json")["tools"])
        gateway.update(load_json("contracts/gateway-cmdb.tools.json")["tools"])
        catalogs = {"gateway": gateway, "knowledge": set(load_json("contracts/knowledge.tools.json")["tools"])}
        license_notice = (ROOT / "LICENSE").read_bytes()
        for row in manifest["skills"]:
            with self.subTest(name=row["name"]):
                folder = ROOT / "skills" / row["name"]
                self.assertEqual((folder / "LICENSE").read_bytes(), license_notice)
                path = folder / "SKILL.md"
                self.assertEqual(validate_skill(path), [])
                header, body = parse_skill(path.read_text(encoding="utf-8"), row["name"])
                for key in ("profile", "phase", "priority", "status"):
                    self.assertEqual(header["metadata"][key], str(row[key]))
                self.assertEqual(set(row["operational_tools"]), set(catalogs))
                for server, tools in row["operational_tools"].items():
                    self.assertLessEqual(set(tools), catalogs[server])
                    self.assertLessEqual(set(tools), set(row["planned_tools"][server]))
                    for tool in tools:
                        self.assertIn(f"`{tool}`", body)
                cases = load_json(folder / "tests/cases.json")
                self.assertEqual(cases["skill"], row["name"])
                self.assertIs(cases["synthetic"], True)
                self.assertEqual({c["category"] for c in cases["cases"]}, {"positive", "negative", "security"})
                triggers = body.split("## Triggers\n", 1)[1].split("\n## ", 1)[0]
                self.assertNotRegex((header["description"] + triggers).lower(), r"\b(dev|qa|prod|production|synthetic|fictional|training)\b")

    def test_markdown_links_resolve(self):
        for folder in (ROOT, ROOT / "docs", ROOT / "skills"):
            paths = folder.glob("*.md") if folder == ROOT else folder.rglob("*.md")
            for path in paths:
                text = path.read_text(encoding="utf-8")
                for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
                    parts = urlsplit(target)
                    if parts.scheme or parts.netloc or not parts.path:
                        continue
                    with self.subTest(document=path.name, link=target):
                        linked = (path.parent / unquote(parts.path)).resolve()
                        self.assertTrue(linked.is_relative_to(ROOT) and linked.is_file())

    def test_ci_only_validates(self):
        path = ROOT / ".github/workflows/ci.yml"
        workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertEqual(set(workflow["on"]), {"pull_request", "push"})
        steps = workflow["jobs"]["validate"]["steps"]
        self.assertTrue(any(step.get("run") == "python -m scripts.ci" for step in steps))
        for step in steps:
            if "uses" in step:
                self.assertRegex(step["uses"], r"^actions/(checkout|setup-python)@[0-9a-f]{40}$")
