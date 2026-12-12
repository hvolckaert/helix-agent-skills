"""Validate Agent Skills format for the operational library."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
SECTIONS = (
    "Status", "Triggers", "Preconditions", "Procedure",
    "Tools", "Evidence", "Output", "Abstention and safety", "Tests",
)


class UniqueLoader(yaml.SafeLoader):
    """Reject duplicate keys instead of silently discarding earlier values."""


def unique_mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise ValueError("YAML keys must be unique strings")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)


def parse_skill(text: str, folder_name: str) -> tuple[dict, str]:
    """Format only. Additional repository conventions are validated separately."""
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise ValueError("SKILL.md must start with YAML frontmatter")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise ValueError("Unclosed frontmatter") from exc
    try:
        header = yaml.load("\n".join(lines[1:end]), Loader=UniqueLoader)
    except yaml.YAMLError as exc:
        raise ValueError("Invalid safe YAML") from exc
    if not isinstance(header, dict) or set(header) - FIELDS:
        raise ValueError("Unknown or invalid frontmatter fields")
    name = header.get("name")
    if (
        not isinstance(name, str) or not 1 <= len(name) <= 64
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
        or name != folder_name
    ):
        raise ValueError("Invalid name or directory mismatch")
    for field, maximum in (("description", 1024), ("compatibility", 500)):
        if field == "description" or field in header:
            value = header.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > maximum:
                raise ValueError(f"Invalid {field}")
    for field in ("license", "allowed-tools"):
        if field in header and (not isinstance(header[field], str) or not header[field].strip()):
            raise ValueError(f"Invalid {field}")
    metadata = header.get("metadata", {})
    if not isinstance(metadata, dict) or any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in metadata.items()
    ):
        raise ValueError("metadata must map strings to strings")
    body = "\n".join(lines[end + 1:]).strip()
    if not body:
        raise ValueError("Empty Markdown body")
    return header, body


def validate_skill(path: Path) -> list[str]:
    errors = []
    try:
        header, body = parse_skill(path.read_text(encoding="utf-8"), path.parent.name)
    except (ValueError, OSError) as exc:
        return [str(exc)]
    # These are repository rules, not claimed client-enforced capabilities.
    metadata = header.get("metadata", {})
    expected_profile = {
        "helix-controlled-form-change": "change-review",
        "helix-sql-investigator": "sql-review",
    }.get(path.parent.name, "readonly")
    if metadata.get("status") != "implemented" or metadata.get("profile") != expected_profile:
        errors.append("Invalid operational skill status or profile")
    if metadata.get("priority") not in {"P0", "P1", "P2"}:
        errors.append("Missing valid priority")
    if "allowed-tools" in header:
        errors.append("Do not pre-authorize tools via experimental metadata")
    for section in SECTIONS:
        if f"## {section}\n" not in body + "\n":
            errors.append(f"Missing repository section: {section}")
    for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", body):
        parts = urlsplit(target)
        if parts.scheme or parts.netloc:
            continue
        linked = (path.parent / unquote(parts.path)).resolve()
        if not linked.is_relative_to(path.parent.resolve()) or not linked.is_file():
            errors.append(f"Reference must exist inside the skill: {target}")
    for required in ("references/scope.md", "tests/cases.json"):
        if not (path.parent / required).is_file():
            errors.append(f"Missing {required}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path)
    args = parser.parse_args()
    directory = args.path or ROOT / "skills"
    paths = [directory / "SKILL.md"] if (directory / "SKILL.md").is_file() else sorted(directory.glob("*/SKILL.md"))
    if not paths:
        print("FAIL: no SKILL.md found")
        return 1
    failures = [(p, error) for p in paths for error in validate_skill(p)]
    for path, error in failures:
        print(f"FAIL {path}: {error}")
    print(f"SKILL.md: {len(paths)} checked, {len(failures)} errors (offline)")
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
