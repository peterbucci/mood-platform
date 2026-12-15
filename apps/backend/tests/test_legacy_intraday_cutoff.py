"""Legacy Fitbit replay uses the same completed-minute boundaries as the diary."""

from datetime import UTC, datetime

from app.services.fitbit_feature_builder import build_feature_payload

MORNING = datetime(2026, 1, 15, 9, tzinfo=UTC)


def test_noon_spike_cannot_change_morning_features_from_the_same_cached_day() -> None:
    steps = [{"time": f"08:{i}:00", "value": v} for i, v in enumerate([0, 5, 7, 9, 11], 55)]
    pulse = [{"time": f"08:{i}:00", "value": v} for i, v in enumerate([65, 70, 75, 70, 70], 55)]
    day = {
        "steps_intraday": {"activities-steps-intraday": {"dataset": steps}},
        "heart_intraday": {"activities-heart-intraday": {"dataset": pulse}},
    }
    early = build_feature_payload(raw_fitbit_data=day, anchor_datetime=MORNING)
    assert early["derived"]["stepsLast5m"] == 32
    assert early["derived"]["hrAvgLast5m"] == 70
    assert early["derived"]["hrNow"] == 70
    assert early["heart_rate"] == {"avg_bpm": 70, "min_bpm": 65, "max_bpm": 75}

    steps.append({"time": "12:00:00", "value": 100})
    pulse.append({"time": "12:00:00", "value": 150})
    noon = build_feature_payload(
        raw_fitbit_data=day, anchor_datetime=MORNING.replace(hour=12, minute=1)
    )
    replay = build_feature_payload(raw_fitbit_data=day, anchor_datetime=MORNING)
    assert replay["derived"]["stepsLast5m"] == 32
    assert replay["derived"]["hrAvgLast5m"] == 70
    assert replay["derived"]["hrNow"] == 70
    assert replay["heart_rate"] == early["heart_rate"]
    assert noon["derived"]["stepsLast5m"] == 100
    assert noon["derived"]["hrAvgLast5m"] == 150


def test_gaps_duplicates_and_late_arrivals_do_not_shift_the_five_minute_window() -> None:
    def samples(before: int, first: int, last: int) -> list[dict]:
        return [
            {"time": "08:59:00", "value": last},
            {"time": "08:54:00", "value": before},
            {"time": "08:55:00", "value": first, "available_at": "2026-01-15T09:00:30Z"},
            {"time": "08:57:00", "value": 100, "available_at": "2026-01-15T09:00:31Z"},
            {"time": "08:58:00", "value": 100, "available_at": "invalid"},
            {"time": "08:59:00", "value": last},
            {"time": "09:00:00", "value": 100},
        ]

    payload = build_feature_payload(
        raw_fitbit_data={
            "steps_intraday": {"activities-steps-intraday": {"dataset": samples(1, 0, 8)}},
            "heart_intraday": {"activities-heart-intraday": {"dataset": samples(58, 68, 72)}},
        },
        anchor_datetime=MORNING.replace(second=30),
    )
    derived = payload["derived"]
    assert derived["stepsLast5m"] == 8
    assert derived["stepsLast15m"] == 9
    assert derived["hrNow"] == 72
    assert derived["hrAvgLast5m"] == 70
    assert derived["hrAvgLast15m"] == 66


def test_calories_and_zone_minutes_exclude_unfinished_buckets() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "calories_intraday": {
                "activities-calories-intraday": {
                    "dataset": [{"time": "08:59:00", "value": 3}, {"time": "09:00:00", "value": 8}]
                }
            },
            "azm_intraday": {
                "activities-active-zone-minutes-intraday": {
                    "dataset": [
                        {"time": "08:59:00", "value": {"activeZoneMinutes": 1}},
                        {"time": "09:00:00", "value": {"activeZoneMinutes": 2}},
                    ]
                }
            },
        },
        anchor_datetime=MORNING,
    )
    assert payload["derived"]["caloriesOutLast3h"] == 3
    assert payload["derived"]["azmLast30m"] == 1


def test_legacy_time_only_rows_respect_fixed_offset_anchor_without_a_named_zone():
    anchor = datetime.fromisoformat("2026-01-15T09:00:00-05:00")
    rows = [{"time": "08:59", "value": 7}, {"time": "13:59", "value": 100}]
    payload = build_feature_payload(
        raw_fitbit_data={"steps_intraday": {"activities-steps-intraday": {"dataset": rows}}},
        anchor_datetime=anchor,
    )
    assert payload["derived"]["stepsLast5m"] == 7


def test_zone_minutes_honor_the_parent_date_and_bucket_size():
    for metadata in ({"dateTime": "2026-01-16"}, {"datasetInterval": 15}):
        parent = {**metadata, "dataset": [{"time": "08:59", "value": {"activeZoneMinutes": 12}}]}
        payload = build_feature_payload(
            raw_fitbit_data={"azm_intraday": {"activities-active-zone-minutes-intraday": parent}},
            anchor_datetime=MORNING,
        )
        assert payload["derived"]["azmLast30m"] is None


def test_explicit_previous_day_buckets_cross_midnight_but_undated_times_do_not_wrap() -> None:
    anchor = datetime(2026, 1, 16, 5, 2, tzinfo=UTC)  # 00:02 in New York
    rows = [
        {"time": "23:58:00", "dateTime": "2026-01-15", "value": 5},
        {"time": "23:59:00", "value": 200},
        {"time": "00:01:00", "value": 11},
        {"value": 300},
    ]
    payload = build_feature_payload(
        raw_fitbit_data={"steps_intraday": {"activities-steps-intraday": {"dataset": rows}}},
        anchor_datetime=anchor,
        client_features={"source_timezone": "America/New_York"},
    )
    assert payload["derived"]["stepsLast5m"] == 16
    assert payload["derived"]["stepsSlopeLast60m"] == 2


def test_dst_fold_requires_an_offset_for_the_repeated_hour() -> None:
    anchor = datetime(2026, 11, 1, 6, 2, tzinfo=UTC)
    rows = [
        {"time": "2026-11-01T01:59:00-04:00", "value": 70},
        {"time": "2026-11-01T01:01:00-05:00", "value": 72},
        {"time": "01:00:00", "value": 100},
    ]
    payload = build_feature_payload(
        raw_fitbit_data={"heart_intraday": {"activities-heart-intraday": {"dataset": rows}}},
        anchor_datetime=anchor,
        client_features={"source_timezone": "America/New_York"},
    )
    assert payload["derived"]["hrAvgLast5m"] == 71
    assert payload["derived"]["hrNow"] == 72


def test_sparse_minutes_do_not_create_a_false_streak_or_a_current_heart_rate() -> None:
    zeros = [{"time": "08:55:00", "value": 0}, {"time": "08:58:00", "value": 0}]
    pulse = [{"time": "08:50:00", "value": 73}]
    payload = build_feature_payload(
        raw_fitbit_data={
            "steps_intraday": {"activities-steps-intraday": {"dataset": zeros}},
            "heart_intraday": {"activities-heart-intraday": {"dataset": pulse}},
        },
        anchor_datetime=MORNING,
    )
    assert payload["derived"]["stepsLast5m"] == 0
    assert payload["derived"]["zeroStreakMax60m"] == 1
    assert payload["derived"]["hrAvgLast15m"] == 73
    assert payload["derived"]["hrNow"] is None
    assert "stale_intraday_heart" in payload["notes"]
