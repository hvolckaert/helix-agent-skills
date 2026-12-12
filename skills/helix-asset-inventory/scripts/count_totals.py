"""Offline checks on a scoped Gateway count and ordered partition totals."""


def valid_total(value):
    return type(value) is int and value >= 0


def observed_total(request, response):
    """Read an explicit total from a successful, matching one-row response."""
    if not isinstance(response, dict) or response.get("error"):
        return None
    if request.get("include_total") is not True or request.get("limit") != 1 or request.get("offset") != 0:
        return None
    if any(response.get(key) != request[key] for key in ("environment", "form", "limit", "offset")):
        return None
    provenance = response.get("provenance")
    if not isinstance(provenance, dict) or provenance.get("environment") != request["environment"]:
        return None
    source = provenance.get("source", {})
    if not isinstance(source, dict) or source.get("form") not in (None, request["form"]):
        return None
    total = response.get("total")
    entries = response.get("entries")
    if valid_total(total) and isinstance(entries, list) and len(entries) == min(total, 1):
        return total
    return None


def covered_total(leaves, start, end, *, null_total=None, changed=False):
    """Sum consecutive final leaves for one verified filter and observation interval.

    Boundaries use the same time scale. None means an unbounded end. Each leaf
    holds (inclusive start, exclusive end, observed total). An all-date count
    also needs the separately observed total for records without a date.
    """
    if changed or not leaves:
        return None
    all_dates = start is None and end is None
    if all_dates and not valid_total(null_total):
        return None
    if not all_dates and null_total is not None:
        return None
    result = null_total if all_dates else 0
    cursor = start
    for index, (lower, upper, total) in enumerate(leaves):
        if lower != cursor or not valid_total(total):
            return None
        if upper is None and (lower is None or index != len(leaves) - 1):
            return None
        if upper is not None and lower is not None and lower >= upper:
            return None
        result += total
        cursor = upper
    return result if cursor == end else None
