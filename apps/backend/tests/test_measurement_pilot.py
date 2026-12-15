"""Offline measurement summaries use only synthetic, excluded pilot rows."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from app import questionnaires
from app.schemas.pilot import PilotExport

from research import measurement_pilot as pilot


def row(day=1, window=1, status="completed", *, score=4, **changes):
    answered = status in ("completed", "late")
    return {
        "day": day,
        "window": window,
        "status": status,
        "delivered": False,
        "timely": status == "completed",
        "time_to_start_seconds": 30 if answered or status == "incomplete" else None,
        "delivery_to_start_seconds": None,
        "completion_seconds": 15 if answered else None,
        "ratings": dict.fromkeys(pilot.ITEMS, score) if answered else None,
        **changes,
    }


def export(rows, **changes):
    return {
        "format": "measurement-pilot-v1",
        "protocol_version": "1.0",
        "questionnaire_version": "v1",
        "questionnaire_sha256": questionnaires.registry.resolve("v1").sha256,
        "status": "finished",
        "elapsed_days": 14,
        "schedule_deviations": 0,
        "rows": rows,
        **changes,
    }


def test_counts_unknown_delivery_and_missing_opportunities_without_imputing_ratings():
    rows = [
        row(delivered=True, delivery_to_start_seconds=12, completion_seconds=8),
        row(7, 2, "late", time_to_start_seconds=930, completion_seconds=18),
        row(7, 3, "expired"),
        row(8, 1, "skipped"),
        row(8, 2, "incomplete"),
        row(8, 3, "pending"),
    ]
    report = pilot.analyze(export(rows, status="active", elapsed_days=7, schedule_deviations=1))
    total = report["overall"]
    assert total["scheduled"] == 6 and total["unknown_delivery"] == 5
    assert total["days_with_prompts"] == 3 and total["unscheduled_or_unavailable"] == 18
    assert total["completion_rate"] == 2 / 6 and total["timely_rate"] == 1 / 6
    for key in ("timely", "late", "expired", "skipped", "incomplete", "pending"):
        assert total[key] == 1
    assert report["windows"]["2"]["timely_rate"] == 0
    assert report["weeks"]["1"]["windows"]["2"]["late"] == 1
    assert report["weeks"]["2"]["unscheduled_or_unavailable"] == 0
    assert report["weeks"]["2"]["incomplete"] == 1
    assert report["ratings"]["energy"]["n"] == 2 and report["activation_energy"]["spearman"] is None
    assert report["delays"]["completion_seconds"] == {"n": 2, "median": 13, "p90": 17}
    assert report["delays"]["time_to_start_seconds"]["n"] == 3
    assert report["delays"]["delivery_to_start_seconds"] == {"n": 1, "median": 12, "p90": 12}
    assert report["quantitative_checks"] is None and report["human_review_required"]
    assert report["schedule_deviations"] == 1


def test_no_opportunities_yet_produces_no_rates_durations_or_scores():
    summary = pilot.analyze(export([], status="scheduled", elapsed_days=0))
    assert summary["overall"]["unscheduled_or_unavailable"] == 0
    assert summary["overall"]["completion_rate"] is None
    assert summary["delays"]["completion_seconds"]["median"] is None
    assert summary["ratings"]["activation"]["floor_fraction"] is None
    assert summary["activation_energy"]["unequal_fraction"] is None
    assert summary["quantitative_checks"] is None


def test_repeated_ranks_and_signed_differences():
    rows = [row(d) for d in range(1, 5)]
    for sample, activation, energy in zip(rows, [1, 1, 4, 7], [7, 4, 4, 1], strict=True):
        sample["ratings"].update(activation=activation, energy=energy)
    summary = pilot.analyze(export(rows))
    scores = summary["ratings"]["activation"]
    assert (scores["min"], scores["max"], scores["distinct"]) == (1, 7, 3)
    assert scores["counts"]["1"] == 2 and scores["counts"]["2"] == 0
    assert scores["floor_fraction"] == 0.5 and scores["ceiling_fraction"] == 0.25
    comparison = summary["activation_energy"]
    assert comparison["mean_activation_minus_energy"] == -0.75
    assert comparison["mean_absolute_difference"] == 3.75
    assert comparison["unequal_fraction"] == 0.75
    # Centered midranks [-1, -1, 0.5, 1.5] and [1.5, 0, 0, -1.5].
    assert comparison["spearman"] == pytest.approx(-3.75 / 4.5)


def test_exact_coverage_and_timeliness_thresholds_do_not_decide_readiness():
    # 30 opportunities on 12 days, 21 timely including 4 of 8 in the last window.
    rows = [
        row(day, w, "completed" if day <= n else "expired", score=1 + day % 3)
        for w, days, n in [(1, 12, 9), (2, 10, 8), (3, 8, 4)]
        for day in range(1, days + 1)
    ]
    summary = pilot.analyze(export(rows))
    assert all(summary["quantitative_checks"].values())
    assert summary["human_review_required"] and summary["excluded_from_prospective"]
    assert "decision" not in summary
    rows.pop()
    assert not pilot.analyze(export(rows))["quantitative_checks"]["timely_each_window"]
    for sample in rows:
        if sample["ratings"]:
            sample["completion_seconds"] = 16
    checks = pilot.analyze(export(rows))["quantitative_checks"]
    assert not checks["coverage"] and not checks["submission_proxy"]


def test_eighty_percent_endpoint_and_impossible_delay():
    rows = [row(d, score=1 if d <= 8 else d - 7) for d in range(1, 11)]
    rows[0].update(completion_seconds=-1, timely=False)
    summary = pilot.analyze(export(rows))
    assert summary["negative_interval_rows"] == 1
    assert summary["delays"]["completion_seconds"]["n"] == 9
    assert not summary["quantitative_checks"]["variation"]
    rows[0]["ratings"] = dict.fromkeys(pilot.ITEMS, 2)
    assert pilot.analyze(export(rows))["quantitative_checks"]["variation"]


@pytest.mark.parametrize(
    "invalid",
    [
        export([row(), row()]),
        export([row(day=15)]),
        export([row(day=3)], status="active", elapsed_days=1),
        export([row()], status="scheduled", elapsed_days=0),
        export([], format="prospective"),
        export([], questionnaire_sha256="0" * 64),
        export([row(timely=1)]),
        export([row(score=True)]),
        export([row(score=8)]),
        export([row(ratings={"stress": 4})]),
        export([row(status="expired", ratings=dict.fromkeys(pilot.ITEMS, 4))]),
        export([row(completion_seconds=float("nan"))]),
        export([row(note="synthetic")]),
    ],
)
def test_invalid_input_is_rejected(invalid):
    with pytest.raises(ValueError, match="Invalid measurement pilot export"):
        pilot.analyze(invalid)


def test_private_cli_accepts_stdin_and_file_and_never_echoes_errors(tmp_path: Path):
    command = [sys.executable, pilot.__file__]
    payload = PilotExport.model_validate(export([row()])).model_dump_json()
    path = tmp_path / "synthetic-private-fixture.json"
    path.write_text(payload, encoding="utf-8")
    expected = subprocess.check_output([*command, str(path)], text=True)
    assert subprocess.check_output([*command, "-"], text=True, input=payload) == expected
    assert json.loads(expected)["private_review_only"]
    assert '"rows"' not in expected and '"day"' not in expected
    path.write_text("private synthetic text", encoding="utf-8")
    result = subprocess.run([*command, str(path)], capture_output=True, text=True)
    assert result.returncode and not result.stdout
    assert "private" not in result.stderr and "Traceback" not in result.stderr
