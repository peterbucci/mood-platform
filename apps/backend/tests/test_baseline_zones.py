from datetime import UTC, datetime, timedelta

import pytest
from app.schemas.predictors import PredictorSnapshot
from app.schemas.wearable import WearableReading
from app.services.features.baselines import personal_features
from app.services.features.snapshot import build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient

ZONE = "America/New_York"


def week(
    instant: str, *, hours_back=24, observation_zone=ZONE, yesterday_zone=ZONE, today_zone=ZONE
):
    now = datetime.fromisoformat(instant)
    yesterday = now - timedelta(hours=hours_back)
    rows = []
    for day in range(8):
        anchor = now if day == 0 else yesterday - timedelta(days=day - 1)
        for minute in range(1, 31):
            point = anchor - timedelta(minutes=minute)
            rows.append(
                WearableReading(
                    subject_id="synthetic",
                    source="watch",
                    signal="steps",
                    record_id=point.isoformat(),
                    revision=1,
                    start_at=point,
                    available_at=point,
                    time_zone={0: today_zone, 1: yesterday_zone}.get(day, ZONE),
                    value=10 if day == 0 else day,
                    unit="steps",
                )
            )
    reader = StaticFitbitPayloadClient(readings=rows)
    snapshot = build_snapshot(reader, subject_id="synthetic", observed_at=now)
    return personal_features(
        reader,
        subject_id="synthetic",
        snapshot=PredictorSnapshot.model_validate(snapshot),
        study_start=datetime(2026, 1, 1, 5, tzinfo=UTC),
        study_zone=ZONE,
        observation_zone=observation_zone,
    )


@pytest.mark.parametrize(
    "noon, hours_back", [("2026-03-08T16:00:00Z", 23), ("2026-11-01T17:00:00Z", 25)]
)
def test_noon_matches_all_seven_local_noons_across_dst(noon, hours_back):
    steps = week(noon, hours_back=hours_back).signals["steps"]
    assert steps.seven.valid_days == 7
    assert steps.seven.mean == 4
    assert steps.seven.deviation == 6
    assert steps.change_per_day == 9


def test_changed_watch_zone_blocks_matching_even_if_diary_zone_stayed_the_same():
    result = week("2026-04-20T16:00:00Z", today_zone="Asia/Taipei")
    assert result.raw.steps_per_observed_minute == 10
    assert result.signals["steps"].seven.missing_reason == "zone_changed"
    assert result.groups()["deviations_7d"] == {}


def test_different_reading_zone_excludes_yesterday_even_when_utc_offsets_match():
    steps = week("2026-04-20T16:00:00Z", yesterday_zone="America/Toronto").signals["steps"]
    assert steps.seven.valid_days == 6
    assert sum(steps.seven.omitted_days.values()) == 1
    assert steps.seven.mean == 4.5
    assert steps.seven.deviation == 5.5
    assert steps.change_per_day is None


@pytest.mark.parametrize(
    "instant, zone",
    [
        ("2026-04-20T16:00:00Z", "Asia/Taipei"),
        ("2026-11-01T05:45:00Z", ZONE),  # first occurrence of 01:45
    ],
)
def test_travel_or_repeated_current_hour_preserves_only_raw_steps(instant, zone):
    features = week(instant, observation_zone=zone)
    assert features.raw.steps_per_observed_minute == 10
    steps = features.signals["steps"]
    assert steps.seven.mean is None
    assert steps.seven.deviation is None
    assert steps.seven.missing_reason
    assert steps.change_per_day is None
