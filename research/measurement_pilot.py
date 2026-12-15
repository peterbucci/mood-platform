"""Summarize a private, excluded feasibility export. Keep the output private for review."""

import json
import math
import sys
from collections import Counter
from pathlib import Path
from statistics import correlation, mean, median, quantiles

ITEMS = ("pleasantness", "activation", "energy", "stress")
VERSION = {
    "format": "measurement-pilot-v1",
    "protocol_version": "1.0",
    "questionnaire_version": "v1",
    "questionnaire_sha256": "7cbd884dc0e9f1185f62a181817c6b86ad1391141a65aa77b700a87f1234c98b",
}
DELAYS = ("time_to_start_seconds", "delivery_to_start_seconds", "completion_seconds")
STATUSES = ("completed", "late", "skipped", "expired", "incomplete", "pending")
WINDOWS = (1, 2, 3)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Invalid measurement pilot export.")


def _validate(export: dict) -> None:
    """Accept only the excluded pilot contract and the exact registered instrument."""
    _require(isinstance(export, dict))
    _require(
        export.keys() == VERSION.keys() | {"status", "elapsed_days", "schedule_deviations", "rows"}
    )
    _require(all(export[k] == v for k, v in VERSION.items()))
    days = export["elapsed_days"]
    status = export["status"]
    _require(type(days) is int and 0 <= days <= 14)
    _require(
        (status == "scheduled" and days == 0 and export["rows"] == [])
        or (status == "active" and days < 14)
        or (status == "finished" and days == 14)
    )
    _require(type(export["schedule_deviations"]) is int and export["schedule_deviations"] >= 0)
    _require(isinstance(export["rows"], list) and len(export["rows"]) <= 42)
    slots = set()
    for row in export["rows"]:
        _require(isinstance(row, dict))
        _require(
            row.keys() == {"day", "window", "status", "delivered", "timely", *DELAYS, "ratings"}
        )
        day, window = row["day"], row["window"]
        _require(type(day) is int and 1 <= day <= min(days + 1, 14))
        _require(type(window) is int and window in WINDOWS)
        _require((day, window) not in slots)
        slots.add((day, window))
        _require(row["status"] in STATUSES)
        _require(type(row["delivered"]) is bool and type(row["timely"]) is bool)
        _require(not row["timely"] or row["status"] == "completed")
        for field in DELAYS:
            value = row[field]
            _require(value is None or (type(value) in (int, float) and math.isfinite(value)))
        started = row["time_to_start_seconds"] is not None
        _require((row["delivery_to_start_seconds"] is not None) == (row["delivered"] and started))
        ratings = row["ratings"]
        if row["status"] in ("completed", "late"):
            _require(started and row["completion_seconds"] is not None)
            _require(isinstance(ratings, dict) and ratings.keys() == set(ITEMS))
            _require(all(type(x) is int and 1 <= x <= 7 for x in ratings.values()))
        else:
            _require(ratings is None and row["completion_seconds"] is None)


def _fraction(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _delay(values: list[float]) -> dict:
    # Inclusive interpolation puts the observed min and max at percentiles 0 and 100.
    if not values:
        return {"n": 0, "median": None, "p90": None}
    return {
        "n": len(values),
        "median": median(values),
        "p90": quantiles(values, n=10, method="inclusive")[-1] if len(values) > 1 else values[0],
    }


def _distribution(values: list[int]) -> dict:
    counts = Counter(values)
    return {
        "n": len(values),
        "counts": {str(i): counts[i] for i in range(1, 8)},
        "distinct": len(counts),
        "min": min(values, default=None),
        "max": max(values, default=None),
        "floor_fraction": _fraction(counts[1], len(values)),
        "ceiling_fraction": _fraction(counts[7], len(values)),
    }


def _ranks(values: list[int]) -> list[float]:
    # Equal scores share the mean of their ranks, including on Python 3.11.
    counts = Counter(values)
    below = 0
    ranks = {}
    for score, n in sorted(counts.items()):
        ranks[score] = below + (n + 1) / 2
        below += n
    return [ranks[score] for score in values]


def _comparison(activation: list[int], energy: list[int]) -> dict:
    differences = [a - e for a, e in zip(activation, energy, strict=True)]
    rho = None
    if len(set(activation)) > 1 and len(set(energy)) > 1:
        rho = correlation(_ranks(activation), _ranks(energy))
    return {
        "n": len(differences),
        "mean_activation_minus_energy": mean(differences) if differences else None,
        "mean_absolute_difference": mean(map(abs, differences)) if differences else None,
        "unequal_fraction": _fraction(sum(d != 0 for d in differences), len(differences)),
        "spearman": rho,
    }


def _counts(rows: list[dict], elapsed_days: set[int], n_windows: int) -> dict:
    # A slot without a synchronized opportunity has no known cause, even after day 14.
    elapsed_slots = len(elapsed_days) * n_windows
    observed = sum(r["day"] in elapsed_days for r in rows)
    known = sum(r["delivered"] for r in rows)
    timely = sum(r["timely"] for r in rows)
    counts = Counter(r["status"] for r in rows)
    completed = counts["completed"] + counts["late"]
    return {
        "scheduled": len(rows),
        "days_with_prompts": len({r["day"] for r in rows}),
        "unscheduled_or_unavailable": elapsed_slots - observed,
        "delivered": known,
        "unknown_delivery": len(rows) - known,
        "completed": completed,
        "timely": timely,
        "late": counts["late"],
        "skipped": counts["skipped"],
        "expired": counts["expired"],
        "incomplete": counts["incomplete"],
        "pending": counts["pending"],
        "completion_rate": _fraction(completed, len(rows)),
        "timely_rate": _fraction(timely, len(rows)),
    }


def _windows(rows: list[dict], days: set[int]) -> dict:
    return {str(w): _counts([r for r in rows if r["window"] == w], days, 1) for w in WINDOWS}


def analyze(export: dict) -> dict:
    """Calculate descriptive statistics. A human must assess feedback and defects separately."""
    _validate(export)
    rows = export["rows"]
    days = set(range(1, export["elapsed_days"] + 1))
    overall = _counts(rows, days, 3)
    windows = _windows(rows, days)
    weeks = {}
    for week in (1, 2):
        week_days = set(range(7 * week - 6, 7 * week + 1))
        subset = [r for r in rows if r["day"] in week_days]
        weeks[str(week)] = {
            **_counts(subset, days & week_days, 3),
            "windows": _windows(subset, days & week_days),
        }
    # The delay check applies to timeliness only. Retain late responses for burden
    # and interpretation, while excluding impossible intervals from delay summaries.
    delays = {
        field: _delay([r[field] for r in rows if r[field] is not None and r[field] >= 0])
        for field in DELAYS
    }
    duration = delays["completion_seconds"]["median"]
    scores = {item: [r["ratings"][item] for r in rows if r["ratings"]] for item in ITEMS}
    distributions = {item: _distribution(values) for item, values in scores.items()}
    criteria = {
        "coverage": overall["scheduled"] >= 30 and overall["days_with_prompts"] >= 12,
        "timely_overall": overall["timely_rate"] is not None and overall["timely_rate"] >= 0.70,
        "timely_each_window": all(
            w["scheduled"] >= 8 and w["timely_rate"] >= 0.50 for w in windows.values()
        ),
        "submission_proxy": duration is not None and duration <= 15,
        "variation": all(
            d["distinct"] >= 3 and max(d["floor_fraction"], d["ceiling_fraction"]) < 0.80
            for d in distributions.values()
        ),
    }
    return {
        "format": "measurement-pilot-summary-v1",
        "private_review_only": True,
        "excluded_from_prospective": True,
        "protocol_version": VERSION["protocol_version"],
        "questionnaire_version": VERSION["questionnaire_version"],
        "status": export["status"],
        "elapsed_days": export["elapsed_days"],
        "schedule_deviations": export["schedule_deviations"],
        "negative_interval_rows": sum(
            any(r[k] is not None and r[k] < 0 for k in DELAYS) for r in rows
        ),
        "overall": overall,
        "windows": windows,
        "weeks": weeks,
        "delays": delays,
        "ratings": distributions,
        "activation_energy": _comparison(scores["activation"], scores["energy"]),
        "quantitative_checks": criteria if export["status"] == "finished" else None,
        "human_review_required": True,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Usage: python research/measurement_pilot.py PATH_OR_-", file=sys.stderr)
        return 2
    try:
        raw = sys.stdin.buffer.read() if argv[0] == "-" else Path(argv[0]).read_bytes()
        summary = json.dumps(analyze(json.loads(raw)), indent=2, allow_nan=False)
    except (OSError, ValueError, OverflowError, RecursionError):
        # File paths, invalid values and parser diagnostics may contain private information.
        print("Could not read a valid v1 measurement pilot export.", file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
