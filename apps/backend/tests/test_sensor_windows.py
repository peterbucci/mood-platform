"""Synthetic measurement windows at observation start, independent of worker time."""

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from app.schemas.wearable import UNITS, Signal, WearableReading
from app.services.features.snapshot import build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient

NINE = datetime(2026, 1, 15, 9, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


def reading(
    signal: Signal,
    start: datetime,
    value: float | None,
    *,
    duration: timedelta | None = MINUTE,
    available: datetime | None = None,
    **changes,
) -> WearableReading:
    end = start + duration if duration else None
    return WearableReading.model_validate(
        {
            "subject_id": "synthetic",
            "signal": signal,
            "source": "watch",
            "record_id": start.isoformat(),
            "revision": 1,
            "time_zone": "UTC",
            "start_at": start,
            "end_at": end,
            "available_at": available or end or start,
            "value": value,
            "unit": UNITS[signal],
            **changes,
        }
    )


def snapshot(rows, cutoff=NINE):
    return build_snapshot(
        StaticFitbitPayloadClient(readings=rows), subject_id="synthetic", observed_at=cutoff
    )


def test_five_minutes_are_unchanged_after_noon_sync_and_too_sparse_for_prediction():
    rows = []
    for i, steps in enumerate([2, 4, 8, 10, 8]):
        start = NINE - (5 - i) * MINUTE
        rows.extend([reading("steps", start, steps), reading("heart_rate", start, 68 + i)])
    before = snapshot(rows)
    assert before["signals"]["steps"]["value"] == 32
    assert before["signals"]["heart_rate"]["value"] == 70
    for key in ("steps", "heart_rate"):
        signal = before["signals"][key]
        assert signal["observed_minutes"] == 5
        assert signal["latest_at"] == "2026-01-15T09:00:00Z"
        assert signal["missing_reason"] == "insufficient_coverage"
    assert before["predictors"] == {}
    noon = NINE.replace(hour=12)
    rows.extend([reading("steps", noon, 100), reading("heart_rate", noon, 150)])
    assert json.dumps(snapshot(reversed(rows))) == json.dumps(before)


def test_one_cached_day_at_two_cutoffs_and_after_correction():
    ten = NINE + 60 * MINUTE
    early = reading("steps", ten - 2 * MINUTE, 5)
    revision = reading("steps", early.start_at, 45, revision=2, available=ten + MINUTE)
    late = reading("heart_rate", ten - 5 * MINUTE, 140, duration=None, available=ten + 2 * MINUTE)
    reader = StaticFitbitPayloadClient(readings=[late, early, revision])
    before = build_snapshot(reader, subject_id="synthetic", observed_at=ten)
    after = build_snapshot(reader, subject_id="synthetic", observed_at=ten + 5 * MINUTE)
    assert before == snapshot([early], ten)
    assert before["signals"]["heart_rate"]["value"] is None
    assert after["signals"]["heart_rate"]["value"] == 140
    assert after["signals"]["steps"]["value"] == 45
    assert build_snapshot(reader, subject_id="synthetic", observed_at=ten) == before


def test_boundary_points_partial_minutes_and_independent_availability_cutoff():
    cutoff = NINE.replace(second=37)
    start = NINE - 30 * MINUTE
    rows = [
        reading("heart_rate", start, 70, duration=None),
        reading("heart_rate", start - timedelta(seconds=1), 130, duration=None),
        reading("heart_rate", NINE, 130, duration=None),
        reading("steps", start - MINUTE, 100),
        reading("steps", NINE - MINUTE, 4, available=cutoff),
        reading("steps", NINE - 2 * MINUTE, 3, available=cutoff + timedelta(microseconds=1)),
        reading("steps", NINE, 20),
        reading("steps", NINE - 10 * MINUTE, 400, duration=5 * MINUTE),
        reading("steps", NINE - 4 * MINUTE, 12, duration=timedelta(seconds=15)),
    ]
    result = snapshot(rows, cutoff)
    assert result["window_start"] == "2026-01-15T08:30:00Z"
    assert result["window_end"] == "2026-01-15T09:00:00Z"
    assert result["signals"]["heart_rate"]["value"] == 70
    assert result["signals"]["steps"]["value"] == 4
    assert result["signals"]["steps"]["available_at"] == result["cutoff"]


@pytest.mark.parametrize(
    "utc",
    [
        "2026-01-15T05:02:00Z",  # midnight in New York
        "2026-03-08T07:02:00Z",  # spring gap
        "2026-11-01T06:02:00Z",  # second 01:02
    ],
)
def test_elapsed_utc_minutes_cross_calendar_and_offset_changes(utc):
    end = datetime.fromisoformat(utc)
    rows = [reading("steps", end - i * MINUTE, 0) for i in range(1, 25)]
    local = end.astimezone(ZoneInfo("America/New_York"))
    result = snapshot(rows, local)
    assert result == snapshot(rows, end)
    assert result["signals"]["steps"]["coverage"] == 0.8
    assert result["signals"]["steps"]["value"] == 0
    assert result["predictors"] == {"steps_per_observed_minute": 0}
    assert result["signals"]["heart_rate"]["missing_reason"] == "absent"


def test_dense_pulse_minutes_have_equal_weight_and_gaps_are_not_imputed():
    rows = [reading("heart_rate", NINE - i * MINUTE, 70, duration=None) for i in range(1, 25)]
    start = NINE - MINUTE
    rows.extend(
        [
            reading("heart_rate", start + timedelta(seconds=10), 118, duration=None),
            reading("heart_rate", start, 70, duration=None, record_id="copy"),
            reading("heart_rate", start, 160, source="second-watch"),
            reading("heart_rate", NINE - 25 * MINUTE, None, missing_reason="gap"),
            reading("steps", start, None, missing_reason="denied"),
        ]
    )
    result = snapshot(rows)
    assert result == snapshot(reversed(rows))
    assert result["predictors"] == {"mean_heart_rate_bpm": 71}
    assert result["signals"]["heart_rate"]["latest_at"] == "2026-01-15T08:59:10Z"
    assert result["signals"]["steps"]["value"] is None
    assert result["signals"]["steps"]["missing_reason"] == "denied"


def test_stale_data_and_conflicting_copies_are_never_counted_as_fresh_coverage():
    steps = [reading("steps", NINE - i * MINUTE, 1) for i in range(6, 30)]
    assert snapshot(steps)["predictors"] == {"steps_per_observed_minute": 1}
    stale = snapshot(steps, NINE.replace(second=1))
    assert stale["signals"]["steps"]["missing_reason"] == "stale"
    assert stale["predictors"] == {}
    conflicting = reading("steps", NINE - 8 * MINUTE, 9, record_id="different")
    result = snapshot([*steps, conflicting])
    assert result["signals"]["steps"]["observed_minutes"] == 23
    assert result["predictors"] == {}


def test_usable_device_wins_over_a_stale_device_with_more_minutes():
    stale = [reading("steps", NINE - i * MINUTE, 90) for i in range(6, 31)]
    fresh = [reading("steps", NINE - i * MINUTE, 4, source="band") for i in range(1, 25)]
    result = snapshot([*stale, *fresh], NINE.replace(second=1))
    assert result["signals"]["steps"]["source"] == "band"
    assert result["predictors"] == {"steps_per_observed_minute": 4}


def test_only_verified_signals_enter_model_and_empty_input_is_explicit():
    daily = reading("steps", NINE - timedelta(days=1), 5000, duration=timedelta(days=1))
    rows = [daily, reading("heart_rate", NINE - MINUTE, 70, subject_id="other")]
    assert snapshot(rows) == snapshot([])
    assert snapshot(rows)["analysis_eligible"] is False
    assert snapshot(rows)["missing_reason"] == "no_measurements"
    with pytest.raises(ValueError, match="offset-aware"):
        snapshot(rows, NINE.replace(tzinfo=None))
