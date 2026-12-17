"""Late delivery changes only which revisions are visible at a fixed observation."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from app.schemas.predictors import (
    COMPLETION_VERSION,
    COMPLETION_WINDOW,
    CompletedPredictorSnapshot,
    PredictorSnapshot,
)
from app.schemas.wearable import UNITS, Signal, WearableReading
from app.services.features.snapshot import build_completed_snapshot, build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from pydantic import ValidationError

START = datetime(2026, 1, 15, 10, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
TICK = timedelta(microseconds=1)
LATE = START + 4 * MINUTE
DEADLINE = START + COMPLETION_WINDOW
OWNER = "synthetic"


def reading(signal: Signal, at: datetime, value: float, **overrides) -> WearableReading:
    return WearableReading.model_validate(
        {
            "subject_id": OWNER,
            "signal": signal,
            "source": "test-watch",
            "record_id": at.isoformat(),
            "revision": 1,
            "time_zone": "UTC",
            "start_at": at,
            "available_at": START,
            "value": value,
            "unit": UNITS[signal],
            **overrides,
        }
    )


def completed(reader, as_of: datetime = DEADLINE, **kwargs):
    return build_completed_snapshot(
        reader, subject_id=OWNER, observed_at=START, availability_cutoff=as_of, **kwargs
    )


def test_late_delivery_restores_coverage_without_changing_original_window_or_replay():
    rows = [reading("heart_rate", START - i * MINUTE, 70) for i in range(4, 27)]
    original = build_snapshot(
        StaticFitbitPayloadClient(readings=rows), subject_id=OWNER, observed_at=START
    )
    assert original["signals"]["heart_rate"]["missing_reason"] == "insufficient_coverage"
    late = reading("heart_rate", START - 2 * MINUTE, 94, available_at=LATE)
    rows.extend(
        [
            late,
            late.model_copy(update={"available_at": DEADLINE}),
            reading("heart_rate", START + MINUTE, 200, available_at=LATE),
            reading("heart_rate", START, 100, available_at=LATE),
            reading("heart_rate", START - MINUTE, 120, available_at=LATE, subject_id="other"),
        ]
    )
    reader = StaticFitbitPayloadClient(readings=reversed(rows))
    assert completed(reader, LATE - TICK)["signals"] == original["signals"]
    result = completed(reader)
    assert result["completion_version"] == COMPLETION_VERSION
    assert result["availability_cutoff"] == "2026-01-16T10:00:00Z"
    for field in ("cutoff", "window_start", "window_end", "extractor_version"):
        assert result[field] == original[field]
    signal = result["signals"]["heart_rate"]
    assert signal["latest_at"] == "2026-01-15T09:58:00Z"
    assert signal["available_at"] == "2026-01-15T10:04:00Z"
    assert signal["source"] == "test-watch"
    assert signal["coverage"] == 0.8
    assert result["predictors"] == {"mean_heart_rate_bpm": 71}
    assert build_snapshot(reader, subject_id=OWNER, observed_at=START) == original


def test_latest_correction_by_deadline_preserves_zero_and_excludes_unfinished_intervals():
    rows = [reading("steps", START - i * MINUTE, 0) for i in range(2, 25)]
    at = START - MINUTE
    rows.extend(
        [
            reading("steps", at, 24),
            reading("steps", at, 0, revision=2, available_at=DEADLINE),
            reading("steps", at, 48, revision=3, available_at=DEADLINE + TICK),
            reading(
                "steps", at, 100, end_at=START + TICK, record_id="unfinished", available_at=LATE
            ),
        ]
    )
    reader = StaticFitbitPayloadClient(readings=rows)
    assert completed(reader, DEADLINE - TICK)["predictors"] == {"steps_per_observed_minute": 1}
    result = completed(reader)
    assert result["signals"]["steps"]["value"] == 0
    assert result["signals"]["steps"]["available_at"] == result["availability_cutoff"]
    assert result["predictors"] == {"steps_per_observed_minute": 0}
    assert build_snapshot(reader, subject_id=OWNER, observed_at=START)["predictors"] == {
        "steps_per_observed_minute": 1
    }


def test_correction_outside_window_supersedes_original_without_reviving_stale_measurements():
    rows = [reading("steps", START - i * MINUTE, 1) for i in range(6, 30)]
    fresh = reading("steps", START - MINUTE, 1)
    moved = reading(
        "steps", START + MINUTE, 1, available_at=LATE, revision=2, record_id=fresh.record_id
    )
    reader = StaticFitbitPayloadClient(readings=[*rows, fresh, moved])
    assert completed(reader, START)["predictors"] == {"steps_per_observed_minute": 1}
    result = completed(reader)
    assert result["signals"]["steps"]["missing_reason"] == "stale"
    assert result["predictors"] == {}


def test_late_sleep_must_have_ended_at_or_before_the_original_instant():
    rows = [
        reading(
            "sleep",
            START - timedelta(hours=8),
            410,
            end_at=START,
            is_main_sleep=True,
            available_at=LATE,
        ),
        reading(
            "sleep",
            START - timedelta(hours=7),
            390,
            end_at=START + TICK,
            is_main_sleep=True,
            available_at=LATE,
        ),
    ]
    reader = StaticFitbitPayloadClient(readings=rows)
    assert build_snapshot(reader, subject_id=OWNER, observed_at=START)["predictors"] == {}
    data = completed(reader)
    signal = data["signals"]["sleep"]
    assert signal["latest_at"] == data["cutoff"]
    assert signal["available_at"] == "2026-01-15T10:04:00Z"
    assert data["predictors"] == {"sleep_minutes": 410}
    signal["latest_at"] = START + TICK
    with pytest.raises(ValidationError):
        CompletedPredictorSnapshot.model_validate(data)


@pytest.mark.parametrize("late_view", [False, True])
def test_deny_before_read_and_distinguish_absent_from_denied(late_view):
    def extract(reader, allowed):
        if late_view:
            return completed(reader, allowed_signals=allowed)
        return build_snapshot(reader, subject_id=OWNER, observed_at=START, allowed_signals=allowed)

    reader = Mock(wraps=StaticFitbitPayloadClient(readings=[reading("steps", START - MINUTE, 5)]))
    denied = extract(reader, frozenset())
    reader.read.assert_not_called()
    assert all(s["missing_reason"] == "denied" for s in denied["signals"].values())
    partial = extract(reader, frozenset({"heart_rate"}))
    reader.read.assert_called_once()
    assert reader.read.call_args.args[0].signals == {"heart_rate"}
    assert partial["signals"]["steps"]["value"] is None
    assert partial["signals"]["steps"]["missing_reason"] == "denied"
    assert partial["signals"]["heart_rate"]["missing_reason"] == "absent"
    assert partial["predictors"] == {}


def test_late_contract_cannot_be_read_as_real_time_or_accept_an_impossible_receipt():
    reader = StaticFitbitPayloadClient(
        readings=[reading("steps", START - MINUTE, 3, available_at=LATE)]
    )
    data = completed(reader)
    checked = CompletedPredictorSnapshot.model_validate(data)
    for value in (data, checked):
        with pytest.raises(ValidationError):
            PredictorSnapshot.model_validate(value)
    for cutoff in (START - TICK, LATE - TICK, DEADLINE + TICK):
        with pytest.raises(ValidationError):
            CompletedPredictorSnapshot.model_validate({**data, "availability_cutoff": cutoff})
    del data["completion_version"], data["availability_cutoff"]
    with pytest.raises(ValidationError):
        PredictorSnapshot.model_validate(data)


def test_invalid_availability_fails_before_read_even_across_offset_changes():
    reader = Mock()
    for cutoff in (START - TICK, DEADLINE + TICK, LATE.replace(tzinfo=None)):
        with pytest.raises(ValueError):
            completed(reader, cutoff)
    local = datetime(2026, 10, 31, 10, tzinfo=ZoneInfo("America/New_York"))
    with pytest.raises(ValueError, match="completion window"):
        build_completed_snapshot(
            reader,
            subject_id=OWNER,
            observed_at=local,
            availability_cutoff=local + timedelta(days=1),
        )
    reader.read.assert_not_called()
