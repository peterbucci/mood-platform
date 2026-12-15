"""Review the local owner's measurement pilot without saving the private export."""

import json
import os
import re
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from research.measurement_pilot import analyze  # noqa: E402


def _owner_key() -> str:
    key = os.environ.get("OWNER_API_KEY")
    if key is None:
        pattern = r"""(?:export\s+)?OWNER_API_KEY\s*=\s*(['"]?)([\w-]+)\1\s*(?:#.*)?"""
        for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
            if match := re.fullmatch(pattern, line.strip()):
                key = match[2]
    if not key or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key):
        raise ValueError
    return key


def _get(key: str, suffix: str) -> dict | None:
    # HTTPConnection neither uses environment proxies nor follows redirects.
    api = HTTPConnection("127.0.0.1", 8000, timeout=10)
    try:
        api.request("GET", "/diary/pilot/" + suffix, headers={"Authorization": f"Bearer {key}"})
        response = api.getresponse()
        if response.status == 401:
            raise PermissionError
        if response.status != 200:
            raise HTTPException
        body = response.read(65_537)
        if len(body) > 65_536:
            raise ValueError
        return json.loads(body)
    finally:
        api.close()


def _number(value: float | None, fmt: str = ".1f") -> str:
    return format(value, fmt) if value is not None else "n/a"


def _report(summary: dict) -> str:
    s = summary["overall"]
    lines = [
        f"Private pilot | {summary['status']} | {summary['elapsed_days']} of 14 days elapsed",
        f"Days with prompts {s['days_with_prompts']} | Completed {s['completed']} | "
        f"On time {s['timely']} | Unknown delivery {s['unknown_delivery']}",
        f"Unscheduled or unavailable slots on full days {s['unscheduled_or_unavailable']}",
        f"{s['late']} late, {s['skipped']} skipped, {s['incomplete']} incomplete, "
        f"{s['expired']} expired, {s['pending']} pending.",
        "\nGroup       Prompts   Completed   On time",
    ]
    groups = {"Overall": s}
    groups.update({f"Window {k}": v for k, v in summary["windows"].items()})
    groups.update({f"Week {k}": v for k, v in summary["weeks"].items()})
    for label, counts in groups.items():
        lines.append(
            f"{label:10} {counts['scheduled']:8} "
            f"{_number(counts['completion_rate'], '.1%'):>11} "
            f"{_number(counts['timely_rate'], '.1%'):>9}"
        )
    lines.append("\nSeconds                         Median      P90")
    for field, label in [
        ("time_to_start_seconds", "Schedule to start"),
        ("delivery_to_start_seconds", "Known delivery to start"),
        ("completion_seconds", "Start to submit (proxy)"),
    ]:
        d = summary["delays"][field]
        lines.append(f"{label:28} {_number(d['median']):>9} {_number(d['p90']):>8}")
    lines.append("\nRatings        Distinct    At 1     At 7")
    for item, scores in summary["ratings"].items():
        lines.append(
            f"{item.capitalize():14} {scores['distinct']:8} "
            f"{_number(scores['floor_fraction'], '.1%'):>7} "
            f"{_number(scores['ceiling_fraction'], '.1%'):>8}"
        )
    pair = summary["activation_energy"]
    lines.append(
        f"Mean activation minus energy {_number(pair['mean_activation_minus_energy'])} | "
        f"Unequal {_number(pair['unequal_fraction'], '.1%')} | "
        f"Spearman {_number(pair['spearman'], '.2f')}"
    )
    lines.append(
        f"\nSchedule deviations {summary['schedule_deviations']} | "
        f"Prompts with negative intervals {summary['negative_interval_rows']}"
    )
    if checks := summary["quantitative_checks"]:
        targets = {
            "coverage": "prompt coverage",
            "timely_overall": "overall timeliness",
            "timely_each_window": "timeliness and coverage per window",
            "submission_proxy": "time to submit",
            "variation": "rating variation",
        }
        failed = [targets[name] for name, passed in checks.items() if not passed]
        lines.append("Targets missed | " + ", ".join(failed) if failed else "Numeric targets met.")
        lines.append("Review weekly feedback and data quality before recording a decision.")
    else:
        lines.append(
            "Record private feedback at the end of each week. Review targets after day 14."
        )
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    if argv not in ([], ["--json"]):
        print("Usage: python scripts/review_pilot.py [--json]", file=sys.stderr)
        return 2
    try:
        key = _owner_key()
    except (OSError, ValueError):
        print("Check OWNER_API_KEY in the environment or project .env.", file=sys.stderr)
        return 1
    try:
        current = _get(key, "current")
        if current is None:
            report = {"status": "not_started"}
            message = "No pilot yet. Review the opt-in in Settings."
        elif current["status"] == "stopped":
            report = {"status": "stopped"}
            message = "Pilot stopped. No measurements were requested."
        else:
            if current["status"] not in ("scheduled", "active", "finished"):
                raise ValueError
            pilot_id = UUID(str(current["id"]))
            export = _get(key, f"{pilot_id}/export")
            if not isinstance(export, dict):
                raise ValueError
            report = analyze(export)
            message = _report(report)
        print(json.dumps(report, indent=2, allow_nan=False) if argv else message)
        return 0
    except PermissionError:
        print("Owner access failed. Check the key for the local diary.", file=sys.stderr)
    except (HTTPException, OSError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        print("Could not review the pilot. Check the local diary API and sync.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
