"""Compare local MCP schema snapshots from the same capture method. No server access."""

import argparse
import json
from pathlib import Path

from jsonschema import Draft202012Validator, SchemaError


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key in catalog")
        result[key] = value
    return result


def load_catalog(paths):
    """Combine disjoint snapshots for one server, such as Gateway and CMDB."""
    tools = {}
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        if not isinstance(data, dict) or not isinstance(data.get("tools"), dict) or not data["tools"]:
            raise ValueError(f"{path}: expected a non-empty tools object")
        for name, tool in data["tools"].items():
            if name in tools:
                raise ValueError(f"{path}: duplicate tool {name}")
            if not isinstance(tool, dict) or not isinstance(tool.get("input_schema"), dict):
                raise ValueError(f"{path}: missing input_schema for {name}")
            for key in ("input_schema", "output_schema"):
                if key in tool:
                    Draft202012Validator.check_schema(tool[key])
            tools[name] = tool
    return tools


def canonical(value):
    # JSON distinguishes true from 1, including in defaults and enumerations.
    return json.dumps(value, sort_keys=True, allow_nan=False)


def schema_changes(old, new, path, *, output):
    """Report structural differences, without claiming schema equivalence."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        if canonical(old) != canonical(new):
            yield f"RISK {path} changed"
        return

    before, after = set(old.get("required", [])), set(new.get("required", []))
    for name in sorted(before ^ after):
        added = name in after
        # A caller must supply new inputs and can no longer rely on dropped outputs.
        level = "RISK" if added != output else "REVIEW"
        yield f"{level} {path}.required.{name} {'added' if added else 'removed'}"

    for key in sorted(old.keys() | new.keys()):
        if key in {"title", "description", "required"}:
            continue
        location = f"{path}.{key}"
        if key in {"properties", "$defs", "patternProperties"}:
            # Compare definitions in place, including recursive references.
            left, right = old.get(key, {}), new.get(key, {})
            for name in sorted(left.keys() | right.keys()):
                child = f"{location}.{name}"
                if name not in right:
                    yield f"RISK {child} removed"
                elif name not in left:
                    yield f"REVIEW {child} added"
                else:
                    yield from schema_changes(left[name], right[name], child, output=output)
        elif key not in old or key not in new:
            yield f"REVIEW {location} {'added' if key in new else 'removed'}"
        elif key in {"items", "additionalProperties", "contains", "not"}:
            yield from schema_changes(old[key], new[key], location, output=output)
        elif key in {"anyOf", "allOf", "oneOf", "prefixItems"}:
            if len(old[key]) != len(new[key]):
                widened = len(new[key]) > len(old[key])
                level = "RISK" if key == "anyOf" and widened == output else "REVIEW"
                yield f"{level} {location} branch count changed"
            for index, (left, right) in enumerate(zip(old[key], new[key])):
                yield from schema_changes(left, right, f"{location}[{index}]", output=output)
        elif key == "enum":
            left, right = set(map(canonical, old[key])), set(map(canonical, new[key]))
            if left != right:
                risk = right - left if output else left - right
                yield f"{'RISK' if risk else 'REVIEW'} {location} changed"
        elif canonical(old[key]) != canonical(new[key]):
            level = "RISK" if key in {"type", "const", "$ref"} else "REVIEW"
            yield f"{level} {location} changed"


def compare(old, new):
    for name in sorted(old.keys() | new.keys()):
        if name not in new:
            yield f"RISK {name} removed"
        elif name not in old:
            yield f"REVIEW {name} added"
        else:
            for field in ("input_schema", "output_schema"):
                path = f"{name}.{field}"
                if field in old[name] and field in new[name]:
                    yield from schema_changes(old[name][field], new[name][field], path,
                                              output=field == "output_schema")
                elif field in old[name]:
                    yield f"RISK {path} removed"
                elif field in new[name]:
                    yield f"REVIEW {path} added"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, nargs="+", required=True)
    parser.add_argument("--candidate", type=Path, nargs="+", required=True)
    args = parser.parse_args()
    try:
        old, new = load_catalog(args.baseline), load_catalog(args.candidate)
        changes = list(compare(old, new))
    except SchemaError:
        parser.error("invalid JSON Schema in catalog")
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
    for change in changes:
        print(change)
    print(f"{len(old)} baseline tools, {len(new)} candidate tools, {len(changes)} differences")
    return int(bool(changes))


if __name__ == "__main__":
    raise SystemExit(main())
