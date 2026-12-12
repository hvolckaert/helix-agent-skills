"""Prepare one bounded Gateway query from complete repository selection tuples."""

import json
from pathlib import Path
import re


SELECTIONS = json.loads((Path(__file__).resolve().parents[1] / "references" / "repository-reads.json").read_text())
LITERAL = re.compile(r'"<([^>]+)>"')


def prepare_read(selection, *, environment, row_field, tuples, used_reads, max_reads=16, offset=0):
    """The caller owns the dispatch counter, verified field labels and remaining pages."""
    if type(used_reads) is not int or type(max_reads) is not int or not 0 <= used_reads < min(16, max_reads):
        raise ValueError("Data read budget exhausted")
    if environment not in ("dev", "qa", "prod") or type(offset) is not int or offset < 0:
        raise ValueError("Invalid target or page")
    if not isinstance(row_field, str) or not row_field.strip() or any(c in row_field for c in "'\"\\<>\r\n"):
        raise ValueError("Unverified row field")
    template = SELECTIONS[selection]
    predicate = template["qualification"].replace("<row field>", row_field)
    required = set(LITERAL.findall(predicate))
    clauses = []
    for keys in tuples:
        if keys.keys() != required:
            raise ValueError("Incomplete or unexpected tuple")
        for value in keys.values():
            if not isinstance(value, str) or not value.strip() or any(
                ord(c) < 32 or c in '"\\$\x7f' for c in value
            ):
                raise ValueError("Unsafe or empty AR literal")
        clauses.append("(" + LITERAL.sub(lambda m: '"' + keys[m[1]] + '"', predicate) + ")")
    if not clauses:
        raise ValueError("Empty selection")
    fields = [row_field if f == "<row field>" else f for f in template["fields"]]
    return {
        "environment": environment, "form": template["form"],
        "qualification": " OR ".join(dict.fromkeys(clauses)),
        "fields": list(dict.fromkeys(fields)),
        "sort": [{"field": row_field, "direction": "asc"}],
        "limit": template["limit"], "offset": offset, "include_total": True,
    }
