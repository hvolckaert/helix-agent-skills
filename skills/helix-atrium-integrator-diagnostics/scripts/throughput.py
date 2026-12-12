"""Compare two adjacent, verified sample intervals from the same step copy."""

import json
import math
import sys


def compare(samples, mode):
    """Return earlier and later rates (rows/s), or None for incomparable samples.

    Each sample has a series [attempt, transformation, step, copy, counter],
    a per-series sequence, a time in epoch seconds and a nonnegative count.
    The caller verifies the invocation, coverage and counter mode at the source.
    """
    if not isinstance(samples, list) or len(samples) != 3 or mode not in ("cumulative", "interval"):
        return None
    if not all(isinstance(sample, dict) for sample in samples):
        return None
    series = samples[0].get("series")
    if not isinstance(series, list) or len(series) != 5:
        return None
    attempt, transformation, step, copy, counter = series
    if not all(isinstance(value, str) and value.strip() for value in (attempt, transformation, step, counter)):
        return None
    if type(copy) is not int or copy < 0:
        return None
    for sample in samples:
        if sample.get("series") != series:
            return None
        if any(type(sample.get(key)) is not int for key in ("sequence", "count")):
            return None
        timestamp = sample.get("time")
        if type(timestamp) not in (int, float) or not math.isfinite(timestamp):
            return None
        if sample["count"] < 0:
            return None
    rates = []
    for previous, current in zip(samples, samples[1:]):
        seconds = current["time"] - previous["time"]
        if seconds <= 0 or current["sequence"] != previous["sequence"] + 1:
            return None
        count = current["count"]
        if mode == "cumulative":
            count -= previous["count"]
            if count < 0:
                return None
        rates.append(count / seconds)
    return rates


if __name__ == "__main__":
    window = json.load(sys.stdin)
    print(json.dumps({"rows_per_second": compare(window["samples"], window["mode"])}))
