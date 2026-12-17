"""Synthetic real-time replays for the exploratory within-person comparison."""

from datetime import UTC, datetime, timedelta

import pytest
from app.schemas.predictors import VERSION, CompletedPredictorSnapshot, PredictorSnapshot
from app.schemas.wearable import UNITS, Signal, WearableReading
from app.services.features.baselines import personal_features
from app.services.features.snapshot import build_completed_snapshot, build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient

NOW = datetime(2026, 2, 15, 10, tzinfo=UTC)
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)
TICK = timedelta(microseconds=1)
OWNER = "synthetic"


def points(
    day: int, value: float, *, signal: Signal = "steps", count: int = 24, offset: int = 0
) -> list[WearableReading]:
    rows = []
    for i in range(1, count + 1):
        start = NOW - day * DAY - (i + offset) * MINUTE
        rows.append(
            WearableReading(
                subject_id=OWNER,
                source="watch",
                record_id=start.isoformat(),
                revision=1,
                signal=signal,
                unit=UNITS[signal],
                time_zone="UTC",
                start_at=start,
                available_at=start,
                value=value,
            )
        )
    return rows


def night(day: int, minutes: int, *, hour: int = 7, name: str = "main", main=True):
    end = NOW.replace(hour=hour) - day * DAY
    return WearableReading(
        subject_id=OWNER,
        source="watch",
        record_id=f"{name}-{day}",
        revision=1,
        signal="sleep",
        unit="minutes",
        time_zone="UTC",
        start_at=end - timedelta(hours=10),
        end_at=end,
        available_at=end,
        value=minutes,
        is_main_sleep=main,
    )


def extract(rows, *, snapshot=None, **kwargs):
    reader = StaticFitbitPayloadClient(readings=rows)
    if snapshot is None:
        snapshot = PredictorSnapshot.model_validate(
            build_snapshot(reader, subject_id=OWNER, observed_at=NOW)
        )
    return personal_features(
        reader,
        subject_id=OWNER,
        snapshot=snapshot,
        **dict(
            {"study_start": NOW - 45 * DAY, "study_zone": "UTC", "observation_zone": "UTC"},
            **kwargs,
        ),
    )


@pytest.mark.parametrize("days", [0, 4, 5, 7, 19, 20, 30])
def test_fixed_windows_enforce_each_minimum_and_never_impute(days):
    rows = points(0, 0)
    for i in range(1, days + 1):
        rows += points(i, i, count=24 if i % 2 else 30)
    result = extract(rows + points(31, 999))
    steps = result.signals["steps"]
    assert result.raw.steps_per_observed_minute == 0
    assert result.feature_version == "personal-baselines-v1"
    assert result.extractor_version == VERSION
    assert result.cutoff == NOW
    for ref, length, need in [(steps.seven, 7, 5), (steps.thirty, 30, 20)]:
        support = min(days, length)
        assert ref.valid_days == support
        assert ref.minimum_days == need
        assert sum(ref.omitted_days.values()) == length - support
        if days < need:
            assert ref.missing_reason == "insufficient_history"
            assert ref.mean is ref.deviation is None
            assert result.groups()[f"deviations_{length}d"] == {}
        else:
            # Days have equal weight even when one has more observations.
            assert ref.mean == (support + 1) / 2
            assert ref.deviation == -ref.mean
            assert ref.missing_reason is None
    assert result.signals["sleep"].seven.missing_reason == "absent"
    assert result.groups()["raw"] == {"steps_per_observed_minute": 0}


def test_gap_stale_signal_and_pre_study_measurements_do_not_extend_the_window():
    rows = points(0, 9) + points(1, 11, count=23) + points(2, 8, offset=5)
    for i in range(3, 10):
        rows += points(i, 0)
    result = extract(rows, study_start=NOW - 7 * DAY - 29 * MINUTE)
    steps = result.signals["steps"]
    assert steps.seven.omitted_days == {"insufficient_coverage": 1, "stale": 1, "before_study": 1}
    assert steps.seven.valid_days == 4 and steps.thirty.valid_days == 4
    assert steps.seven.mean is None
    assert steps.change_per_day is None
    assert steps.change_missing_reason == "insufficient_coverage"
    assert result.groups(include_rates=True)["change_per_day"] == {}


def test_fixed_deadline_excludes_newer_corrections_late_uploads_and_future_spikes():
    current = points(0, 85, signal="heart_rate")
    history = [r for day in range(1, 6) for r in points(day, 70, signal="heart_rate")]
    # A historic sample first uploaded exactly at the check-in is known.
    history[0] = history[0].model_copy(update={"available_at": NOW})
    earlier = extract(current + history)
    assert earlier.signals["heart_rate"].seven.valid_days == 5
    newer = history[0].model_copy(update={"revision": 2, "value": 999, "available_at": NOW + TICK})
    later = [
        r.model_copy(update={"available_at": NOW + TICK})
        for r in points(6, 999, signal="heart_rate")
    ]
    pollution = [newer, *later, *points(-1, 999, signal="heart_rate")]
    for key, val in [("subject_id", "another"), ("source", "unrelated")]:
        pollution += [r.model_copy(update={key: val}) for r in points(6, 999, signal="heart_rate")]
    replay = extract(reversed(current + history + history + pollution))
    assert replay == earlier
    assert replay.groups() == {
        "raw": {"mean_heart_rate_bpm": 85},
        "means_7d": {"mean_heart_rate_bpm_mean_7d": 70},
        "deviations_7d": {"mean_heart_rate_bpm_deviation_7d": 15},
        "means_30d": {},
        "deviations_30d": {},
    }
    assert replay.groups(include_rates=True)["change_per_day"] == {
        "mean_heart_rate_bpm_change_per_day": 15
    }
    # An already-visible correction that moved the sample out of the
    # reference window must supersede it before the window is selected.
    moved = newer.model_copy(update={"start_at": NOW - DAY - 40 * MINUTE, "available_at": NOW})
    corrected = extract(current + history + [moved])
    assert corrected.signals["heart_rate"].seven.valid_days == 4
    assert corrected.signals["heart_rate"].seven.mean is None


def test_prior_wake_dates_exclude_current_sleep_naps_duplicates_and_delayed_revisions():
    # The last main sleep ended yesterday, less than 24 hours ago.
    rows = [night(1, 425, hour=11), night(1, 225, name="early"), night(0, 30, hour=9, main=False)]
    rows += [night(i, 400) for i in range(2, 7)]
    rows += [
        night(2, 200, hour=6, name="earlier"),
        night(2, 150, name="tie"),
        night(2, 125, hour=8, name="nap", main=False),
        night(2, 500).model_copy(update={"revision": 2, "available_at": NOW + TICK}),
        night(7, 111).model_copy(update={"time_zone": "Europe/London"}),
        night(8, 550),
    ]
    summary = extract(rows).signals["sleep"]
    assert summary.seven.valid_days == 5
    assert summary.seven.omitted_days == {"current_sleep": 1, "zone_changed": 1}
    assert summary.seven.mean == 400
    assert summary.seven.deviation == summary.change_per_day == 25
    assert summary.thirty.valid_days == 6
    assert summary.thirty.mean is None
    assert extract(rows[::-1]).signals["sleep"] == summary


def test_missing_previous_night_is_not_bridged_and_pre_study_sleep_is_excluded():
    rows = [night(0, 400)] + [night(i, 430) for i in range(2, 8)]
    summary = extract(rows, study_start=NOW.replace(hour=0) - 7 * DAY).signals["sleep"]
    assert summary.seven.omitted_days == {"absent": 1, "before_study": 1}
    assert summary.seven.deviation == -30
    assert summary.change_missing_reason == "absent"
    assert summary.change_per_day is None


def test_explicit_sleep_gaps_and_inconsistent_wake_dates():
    gap = night(1, 420).model_copy(
        update={"value": None, "missing_reason": "gap", "is_main_sleep": None}
    )
    summary = extract([night(0, 400), gap]).signals["sleep"]
    assert summary.seven.omitted_days == {"gap": 1, "absent": 6}
    assert summary.change_missing_reason == "gap"
    reader = StaticFitbitPayloadClient(readings=[night(0, 400)])
    data = build_snapshot(reader, subject_id=OWNER, observed_at=NOW)
    data["signals"]["sleep"]["wake_date"] = (NOW - DAY).date().isoformat()
    with pytest.raises(ValueError, match="wake date"):
        extract([], snapshot=PredictorSnapshot.model_validate(data))


def test_reject_completed_view_and_invalid_study_bounds():
    reader = StaticFitbitPayloadClient(readings=points(0, 30))
    completed = build_completed_snapshot(
        reader, subject_id=OWNER, observed_at=NOW, availability_cutoff=NOW + DAY
    )
    with pytest.raises(ValueError, match="real-time"):
        extract([], snapshot=CompletedPredictorSnapshot.model_validate(completed))
    for start in (NOW.replace(tzinfo=None), NOW + TICK):
        with pytest.raises(ValueError, match="study start"):
            extract([], study_start=start)
    with pytest.raises(ValueError, match="IANA"):
        extract([], study_zone="Not/AZone")
