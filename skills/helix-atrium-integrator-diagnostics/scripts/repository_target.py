"""Extract a literal repository name and directory from one UDM invocation entry."""

import json
import re
import sys


def repository_target(entry_type, attributes):
    """Decode the observed length-prefixed layout. Incomplete selectors return None."""
    if entry_type not in ("JOB", "TRANS") or not isinstance(attributes, str):
        return None
    position = 0

    def token():
        nonlocal position
        end = attributes.index("\\", position)
        value = attributes[position:end]
        position = end + 1
        return value

    def integer():
        raw = token()
        if not re.fullmatch(r"[0-9]{1,9}", raw):
            raise ValueError
        return int(raw)

    def counted_text():
        nonlocal position
        length = integer()
        end = position + length
        if attributes[end:end + 1] != "\\":
            raise ValueError
        value = attributes[position:end]
        position = end + 1
        return value

    selectors = {}
    try:
        for _ in range(integer()):
            key = counted_text()
            index = integer()
            value = counted_text()
            numeric_value = token()
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", numeric_value):
                return None
            if key in ("specification_method", "name", "dir_path"):
                if index != 0 or key in selectors:
                    return None
                selectors[key] = value
    except ValueError:
        return None
    if position != len(attributes) or selectors.get("specification_method") != "rep_name":
        return None
    name = selectors.get("name", "")
    directory = selectors.get("dir_path", "")
    if not name.strip() or "/" in name or not directory.startswith("/"):
        return None
    if any(token in name + directory for token in ("$", "%%", "\\", "\x7f")):
        return None
    if any(ord(char) < 32 for char in name + directory):
        return None
    if name in (".", "..") or (directory != "/" and any(
        part in ("", ".", "..") for part in directory[1:].split("/")
    )):
        return None
    return {"type": entry_type, "name": name, "directory": directory}


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        target = repository_target(data.get("entry_type"), data.get("attributes")) if isinstance(data, dict) else None
    except (ValueError, UnicodeError):
        target = None
    print(json.dumps(target))
