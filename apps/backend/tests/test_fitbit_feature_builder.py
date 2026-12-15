from __future__ import annotations

import json
from datetime import UTC, datetime

from app.services.fitbit_feature_builder import (
    build_feature_payload,
    features_from_breathing_rate,
    features_from_hrv,
    features_from_nutrition,
    features_from_spo2,
    features_from_temp,
    features_from_water,
)


def test_features_from_hrv_missing_adds_missing_note() -> None:
    notes: list[str] = []
    features = features_from_hrv(blob=_missing_blob("not_found"), notes=notes)

    assert features == {"daily_rmssd": None, "deep_rmssd": None, "coverage": None}
    assert notes == ["missing_hrv"]


def test_features_from_hrv_partial_adds_partial_note() -> None:
    notes: list[str] = []
    features = features_from_hrv(
        blob=_present_blob({"hrv": [{"value": {"dailyRmssd": 32.4}}]}),
        notes=notes,
    )

    assert features["daily_rmssd"] == 32.4
    assert features["deep_rmssd"] is None
    assert features["coverage"] is None
    assert notes == ["partial_hrv"]


def test_features_from_hrv_missing_coverage_only_does_not_add_partial_note() -> None:
    notes: list[str] = []
    features = features_from_hrv(
        blob=_present_blob({"hrv": [{"value": {"dailyRmssd": 32.4, "deepRmssd": 21.9}}]}),
        notes=notes,
    )

    assert features["daily_rmssd"] == 32.4
    assert features["deep_rmssd"] == 21.9
    assert features["coverage"] is None
    assert notes == []


def test_features_from_breathing_rate_missing_or_partial_add_notes() -> None:
    missing_notes: list[str] = []
    missing_features = features_from_breathing_rate(
        blob=_missing_blob("not_found"),
        notes=missing_notes,
    )
    assert missing_features == {"sleeping_br": None}
    assert missing_notes == ["missing_breathing_rate"]

    partial_notes: list[str] = []
    partial_features = features_from_breathing_rate(
        blob=_present_blob({"br": [{"value": {}}]}),
        notes=partial_notes,
    )
    assert partial_features == {"sleeping_br": None}
    assert partial_notes == ["partial_breathing_rate"]


def test_features_from_breathing_rate_forbidden_adds_forbidden_note() -> None:
    notes: list[str] = []
    features = features_from_breathing_rate(
        blob=_missing_blob("forbidden_scope"),
        notes=notes,
    )

    assert features == {"sleeping_br": None}
    assert notes == ["missing_breathing_rate_forbidden"]


def test_features_from_spo2_missing_or_partial_add_notes() -> None:
    missing_notes: list[str] = []
    missing_features = features_from_spo2(blob=_missing_blob("not_found"), notes=missing_notes)
    assert missing_features == {"avg_spo2": None, "min_spo2": None, "max_spo2": None}
    assert missing_notes == ["missing_spo2"]

    partial_notes: list[str] = []
    partial_features = features_from_spo2(
        blob=_present_blob({"spo2": [{"value": {"avg": 97.3}}]}),
        notes=partial_notes,
    )
    assert partial_features["avg_spo2"] == 97.3
    assert partial_features["min_spo2"] is None
    assert partial_features["max_spo2"] is None
    assert partial_notes == ["partial_spo2"]


def test_features_from_temp_missing_or_partial_add_notes() -> None:
    missing_notes: list[str] = []
    missing_features = features_from_temp(blob=_missing_blob("not_found"), notes=missing_notes)
    assert missing_features == {"skin_temp_deviation_c": None}
    assert missing_notes == ["missing_temp"]

    partial_notes: list[str] = []
    partial_features = features_from_temp(
        blob=_present_blob({"tempSkin": [{"value": {}}]}),
        notes=partial_notes,
    )
    assert partial_features == {"skin_temp_deviation_c": None}
    assert partial_notes == ["partial_temp"]


def test_features_from_nutrition_missing_or_partial_add_notes() -> None:
    missing_notes: list[str] = []
    missing_features = features_from_nutrition(blob=_missing_blob("not_found"), notes=missing_notes)
    assert missing_features == {
        "calories_in_kcal": None,
        "carbs_g": None,
        "fat_g": None,
        "protein_g": None,
    }
    assert missing_notes == ["missing_nutrition"]

    partial_notes: list[str] = []
    partial_features = features_from_nutrition(
        blob=_present_blob({"summary": {"calories": 2200}}),
        notes=partial_notes,
    )
    assert partial_features["calories_in_kcal"] == 2200
    assert partial_features["carbs_g"] is None
    assert partial_features["fat_g"] is None
    assert partial_features["protein_g"] is None
    assert partial_notes == ["partial_nutrition"]


def test_features_from_water_missing_or_partial_add_notes() -> None:
    missing_notes: list[str] = []
    missing_features = features_from_water(blob=_missing_blob("not_found"), notes=missing_notes)
    assert missing_features == {"water_ml": None}
    assert missing_notes == ["missing_water"]

    partial_notes: list[str] = []
    partial_features = features_from_water(
        blob=_present_blob({"summary": {}}),
        notes=partial_notes,
    )
    assert partial_features == {"water_ml": None}
    assert partial_notes == ["partial_water"]


def test_build_feature_payload_contains_new_sections_and_notes() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "activity_summary": _present_blob(
                {
                    "summary": {
                        "steps": 5432,
                        "caloriesOut": 1900,
                        "lightlyActiveMinutes": 50,
                        "fairlyActiveMinutes": 20,
                        "veryActiveMinutes": 10,
                    },
                    "activities": [{"name": "walk"}],
                }
            ),
            "sleep": _present_blob({"sleep": [{"minutesAsleep": 420, "efficiency": 92}]}),
            "heart": _present_blob(
                {
                    "activities-heart": [{"value": {"restingHeartRate": 58}}],
                    "activities-heart-intraday": {"dataset": [{"value": 55}, {"value": 85}]},
                }
            ),
            "hrv": _missing_blob("not_found"),
            "breathing_rate": _present_blob({"br": [{"value": {"breathingRate": 13.8}}]}),
            "spo2": _present_blob({"spo2": [{"value": {"avg": 97.6, "min": 95, "max": 99}}]}),
            "temp": _present_blob({"tempSkin": [{"value": {"nightlyRelative": -0.3}}]}),
            "nutrition": _present_blob({"summary": {"calories": 2100, "carbs": 240}}),
            "water": _present_blob({"summary": {"water": 1800}}),
        }
    )

    assert payload["steps"]["count"] == 5432
    assert payload["activity"]["active_zone_minutes"] == 80
    assert payload["hrv"] == {"daily_rmssd": None, "deep_rmssd": None, "coverage": None}
    assert payload["breathing_rate"]["sleeping_br"] == 13.8
    assert payload["spo2"]["avg_spo2"] == 97.6
    assert payload["temp"]["skin_temp_deviation_c"] == -0.3
    assert payload["nutrition"]["calories_in_kcal"] == 2100
    assert payload["water"]["water_ml"] == 1800
    assert "missing_hrv" in payload["notes"]
    assert "partial_nutrition" in payload["notes"]


def test_build_feature_payload_derives_intraday_metrics_when_available() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "steps_intraday": _present_blob(
                {
                    "activities-steps-intraday": {
                        "dataset": [
                            {"time": "12:00:00", "value": 0},
                            {"time": "12:01:00", "value": 5},
                            {"time": "12:02:00", "value": 7},
                            {"time": "12:03:00", "value": 9},
                            {"time": "12:04:00", "value": 11},
                        ]
                    }
                }
            ),
            "calories_intraday": _present_blob(
                {
                    "activities-calories-intraday": {
                        "dataset": [
                            {"time": "12:00:00", "value": 1.0},
                            {"time": "12:01:00", "value": 1.1},
                            {"time": "12:02:00", "value": 1.2},
                            {"time": "12:03:00", "value": 1.3},
                            {"time": "12:04:00", "value": 1.4},
                        ]
                    }
                }
            ),
            "azm_intraday": _present_blob(
                {
                    "activities-active-zone-minutes-intraday": {
                        "dataset": [
                            {
                                "time": "12:00:00",
                                "value": {
                                    "activeZoneMinutes": 0,
                                    "fatBurnActiveZoneMinutes": 0,
                                    "cardioActiveZoneMinutes": 0,
                                    "peakActiveZoneMinutes": 0,
                                },
                            },
                            {
                                "time": "12:01:00",
                                "value": {
                                    "activeZoneMinutes": 1,
                                    "fatBurnActiveZoneMinutes": 1,
                                    "cardioActiveZoneMinutes": 0,
                                    "peakActiveZoneMinutes": 0,
                                },
                            },
                        ]
                    }
                }
            ),
            "heart_intraday": _present_blob(
                {
                    "activities-heart-intraday": {
                        "dataset": [
                            {"time": "12:00:00", "value": 64},
                            {"time": "12:01:00", "value": 70},
                        ]
                    }
                }
            ),
        },
        anchor_datetime=datetime(2026, 3, 5, 12, 5, tzinfo=UTC),
    )

    derived = payload["derived"]
    assert derived["stepsLast5m"] == 32.0
    assert derived["caloriesOutLast3h"] == 6.0
    assert derived["azmLast30m"] == 1.0
    assert derived["hrNow"] == 70.0
    assert "missing_intraday_steps" not in payload["notes"]
    assert "missing_intraday_calories" not in payload["notes"]
    assert "missing_intraday_azm" not in payload["notes"]
    assert "missing_intraday_heart" not in payload["notes"]


def test_build_feature_payload_populates_top_level_heart_rate_from_intraday_series() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "heart_intraday": _present_blob(
                {
                    "activities-heart-intraday": {
                        "dataset": [
                            {"time": "12:00:00", "value": 70},
                            {"time": "12:01:00", "value": None},
                            {"time": "12:02:00", "value": "bad"},
                            {"time": "12:03:00", "value": 90},
                            {"time": "12:04:00", "value": 80},
                        ]
                    }
                }
            )
        },
        anchor_datetime=datetime(2026, 3, 5, 12, 5, tzinfo=UTC),
    )

    assert payload["heart_rate"] == {"avg_bpm": 80.0, "min_bpm": 70.0, "max_bpm": 90.0}


def test_build_feature_payload_keeps_top_level_heart_rate_null_without_intraday_series() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "heart": _present_blob(
                {
                    "activities-heart": [
                        {"dateTime": "2026-03-01", "value": {"restingHeartRate": 58}},
                        {"dateTime": "2026-03-02", "value": {"restingHeartRate": 59}},
                    ]
                }
            )
        },
        anchor_datetime=datetime(2026, 3, 5, 12, 5, tzinfo=UTC),
    )

    assert payload["heart_rate"] == {"avg_bpm": None, "min_bpm": None, "max_bpm": None}
    assert "missing_intraday_hr_day_stats" in payload["notes"]


def test_build_feature_payload_sets_top_level_hrv_coverage_from_intraday_mean() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "hrv": _present_blob({"hrv": [{"value": {"dailyRmssd": 32.4, "deepRmssd": 21.8}}]}),
            "hrv_all": _present_blob(
                {
                    "hrv": [
                        {
                            "dateTime": "2026-03-05",
                            "minutes": [
                                {"value": {"rmssd": 20.0, "coverage": 0.7, "lf": 10.0, "hf": 5.0}},
                                {"value": {"rmssd": 24.0, "coverage": 0.9, "lf": 20.0, "hf": 10.0}},
                            ],
                        }
                    ]
                }
            ),
        }
    )

    assert payload["derived"]["hrvIntradayCoverageMean"] == 0.8
    assert payload["hrv"]["coverage"] == 0.8


def test_build_feature_payload_sets_top_level_hrv_coverage_fallback_without_intraday() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "hrv": _present_blob({"hrv": [{"value": {"dailyRmssd": 32.4, "deepRmssd": 21.8}}]}),
        }
    )

    assert payload["hrv"]["coverage"] == 0.5


def test_build_feature_payload_gates_evening_restlessness_by_anchor_hour() -> None:
    raw_fitbit_data = {
        "steps_intraday": _present_blob(
            {
                "activities-steps-intraday": {
                    "dataset": [
                        {"time": "19:00:00", "value": 100},
                        {"time": "19:01:00", "value": 100},
                    ]
                }
            }
        )
    }

    morning_payload = build_feature_payload(
        raw_fitbit_data=raw_fitbit_data,
        anchor_datetime=datetime(2026, 3, 5, 8, 0, tzinfo=UTC),
    )
    evening_payload = build_feature_payload(
        raw_fitbit_data=raw_fitbit_data,
        anchor_datetime=datetime(2026, 3, 5, 20, 0, tzinfo=UTC),
    )

    assert morning_payload["derived"]["eveningRestlessnessScore"] is None
    assert evening_payload["derived"]["eveningRestlessnessScore"] is not None
    assert 0.0 <= evening_payload["derived"]["eveningRestlessnessScore"] <= 1.0


def test_build_feature_payload_computes_sleep_fragmentation_from_awake_ratio() -> None:
    payload = build_feature_payload(
        anchor_datetime=datetime(2026, 3, 5, 12, tzinfo=UTC),
        raw_fitbit_data={
            "sleep": _present_blob(
                {
                    "sleep": [
                        {
                            "isMainSleep": True,
                            "minutesAsleep": 300,
                            "minutesAwake": 30,
                            "startTime": "2026-03-04T23:15:00-05:00",
                            "endTime": "2026-03-05T05:45:00-05:00",
                            "levels": {
                                "summary": {
                                    "deep": {"minutes": 80},
                                    "rem": {"minutes": 40},
                                    "light": {"minutes": 180},
                                    "wake": {"minutes": 30},
                                }
                            },
                        }
                    ]
                }
            )
        },
    )

    assert round(payload["derived"]["sleepFragmentationScore"], 6) == round(30.0 / 330.0, 6)
    assert "missing_sleep_fragmentation_detail" not in payload["notes"]


def test_build_feature_payload_computes_sleep_fragmentation_from_wake_summary_fallback() -> None:
    payload = build_feature_payload(
        anchor_datetime=datetime(2026, 3, 5, 12, tzinfo=UTC),
        raw_fitbit_data={
            "sleep": _present_blob(
                {
                    "sleep": [
                        {
                            "isMainSleep": True,
                            "minutesAsleep": 360,
                            "startTime": "2026-03-04T23:15:00-05:00",
                            "endTime": "2026-03-05T06:15:00-05:00",
                            "levels": {
                                "summary": {
                                    "deep": {"minutes": 90},
                                    "rem": {"minutes": 45},
                                    "light": {"minutes": 225},
                                    "wake": {"minutes": 24},
                                }
                            },
                        }
                    ]
                }
            )
        },
    )

    assert round(payload["derived"]["sleepFragmentationScore"], 6) == round(24.0 / 384.0, 6)
    assert "missing_sleep_fragmentation_detail" not in payload["notes"]


def test_sleep_uses_the_same_completed_main_session_for_both_sections() -> None:
    older = {
        "isMainSleep": True,
        "startTime": "2026-03-06T23:50:00-05:00",
        "endTime": "2026-03-07T05:50:00-05:00",
        "minutesAsleep": 360,
    }
    current = {
        "isMainSleep": True,
        "startTime": "2026-03-08T00:10:00-05:00",
        "endTime": "2026-03-08T09:10:00-04:00",
        "minutesAsleep": 480,
        "efficiency": 92,
        "levels": {"summary": {"deep": {"minutes": 60}}},
    }
    later = {**current, "endTime": "2026-03-08T15:00:00-04:00", "minutesAsleep": 45}
    excluded = [
        {**later, "isMainSleep": False, "startTime": "2026-03-08T14:00:00-04:00"},
        {**later, "available_at": "2026-03-08T16:00:01-04:00"},
        {**later, "endTime": None},
        {**later, "endTime": "2026-03-08T16:01:00-04:00"},
        {**later, "isMainSleep": "false"},
    ]
    for sessions in ([older, current], [current, older]):
        payload = build_feature_payload(
            anchor_datetime=datetime(2026, 3, 8, 20, tzinfo=UTC),
            raw_fitbit_data={
                "sleep": {"sleep": [*excluded, *sessions]},
                "sleep_range": _present_blob({"sleep": [older, current, current]}),
            },
        )
        assert payload["sleep"] == {
            "total_sleep_minutes": 480,
            "deep_sleep_minutes": 60,
            "sleep_efficiency_pct": 92,
        }
        derived = payload["derived"]
        assert derived["sleepDurationLastNightHrs"] == 8
        assert derived["sleepOnsetLocalHour"] == 0
        assert derived["wakeTimeLocalHour"] == 9
        assert derived["deepRatio"] == 0.125
        assert derived["sleepValidNights7d"] == 2
        assert derived["sleepDebtHrs"] == 1
        assert derived["bedtimeStdDev7d"] == 10 / 60


def test_sleep_breaks_equal_end_time_ties_by_log_id_independent_of_order() -> None:
    first = {
        "isMainSleep": True,
        "startTime": "2026-03-08T00:00:00Z",
        "endTime": "2026-03-08T08:00:00Z",
        "minutesAsleep": 480,
        "logId": 10,
    }
    second = {**first, "minutesAsleep": 360, "logId": 20}
    for entries in ([first, second], [second, first]):
        payload = build_feature_payload(
            anchor_datetime=datetime(2026, 3, 8, 8, tzinfo=UTC),
            raw_fitbit_data={"sleep": {"sleep": entries}},
        )
        assert payload["sleep"]["total_sleep_minutes"] == 480
        assert payload["derived"]["sleepValidNights7d"] == 1
        assert payload["derived"]["sleepDebtHrs"] == 0


def test_sleep_resolves_local_wall_times_and_rejects_impossible_duration() -> None:
    session = {
        "isMainSleep": True,
        "startTime": "2026-03-07T23:00:00",
        "endTime": "2026-03-08T07:00:00",
        "minutesAsleep": 420,
    }
    # The clock jumps forward, so only seven hours elapsed.
    impossible = {**session, "minutesAsleep": 480, "endTime": "2026-03-08T07:15:00"}
    payload = build_feature_payload(
        anchor_datetime=datetime(2026, 3, 8, 12, tzinfo=UTC),
        client_features={"source_timezone": "America/New_York"},
        raw_fitbit_data={"sleep_range": _present_blob({"sleep": [impossible, session]})},
    )
    assert payload["sleep"]["total_sleep_minutes"] == 420
    assert payload["derived"]["sleepValidNights7d"] == 1
    assert payload["derived"]["bedtimeStdDev7d"] is None


def test_no_main_sleep_never_uses_a_nap_or_incomplete_session() -> None:
    nap = {
        "isMainSleep": False,
        "startTime": "2026-03-08T13:00:00Z",
        "endTime": "2026-03-08T14:00:00Z",
        "minutesAsleep": 60,
    }
    for entries in ([], [nap, {**nap, "isMainSleep": True, "endTime": None}]):
        payload = build_feature_payload(
            anchor_datetime=datetime(2026, 3, 8, 15, tzinfo=UTC),
            raw_fitbit_data={"sleep": _present_blob({"sleep": entries})},
        )
        assert payload["sleep"] == {}
        assert payload["derived"]["sleepDurationLastNightHrs"] is None
        assert payload["derived"]["sleepDebtHrs"] is None
        assert payload["derived"]["sleepValidNights7d"] == 0
        assert "missing_sleep" in payload["notes"]
        assert "missing_sleep_range" in payload["notes"]


def test_precomputed_sleep_summary_is_still_returned_as_supplied() -> None:
    summary = {"total_sleep_minutes": 405, "sleep_efficiency_pct": 90}
    payload = build_feature_payload(raw_fitbit_data={"sleep": summary})
    assert payload["sleep"] == summary
    assert payload["derived"]["sleepValidNights7d"] == 0


def test_build_feature_payload_derives_intraday_azm_from_minutes_shape() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "azm_intraday": _present_blob(
                {
                    "activities-active-zone-minutes-intraday": [
                        {
                            "dateTime": "2026-03-05",
                            "minutes": [
                                {
                                    "minute": "2026-03-05T12:00:00",
                                    "value": {
                                        "activeZoneMinutes": 0,
                                        "fatBurnActiveZoneMinutes": 0,
                                        "cardioActiveZoneMinutes": 0,
                                        "peakActiveZoneMinutes": 0,
                                    },
                                },
                                {
                                    "minute": "2026-03-05T12:01:00",
                                    "value": {
                                        "activeZoneMinutes": 2,
                                        "fatBurnActiveZoneMinutes": 1,
                                        "cardioActiveZoneMinutes": 1,
                                        "peakActiveZoneMinutes": 0,
                                    },
                                },
                            ],
                        }
                    ]
                }
            )
        },
        anchor_datetime=datetime(2026, 3, 5, 12, 5, tzinfo=UTC),
    )

    derived = payload["derived"]
    assert derived["azmLast30m"] == 2.0
    assert derived["azmFatBurnMinutes"] == 1.0
    assert derived["azmCardioMinutes"] == 1.0
    assert "missing_intraday_azm" not in payload["notes"]


def test_build_feature_payload_uses_breathing_all_and_spo2_range() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "breathing_rate": _present_blob({"br": [{"value": {"breathingRate": 10.2}}]}),
            "breathing_rate_all": _present_blob(
                {
                    "br": [
                        {
                            "value": {
                                "deepSleepSummary": {"breathingRate": 10.9},
                                "remSleepSummary": {"breathingRate": 11.3},
                                "lightSleepSummary": {"breathingRate": 9.8},
                            }
                        }
                    ]
                }
            ),
            "breathing_rate_range": _present_blob(
                {
                    "br": [
                        {"value": {"breathingRate": 10.1}},
                        {"value": {"breathingRate": 10.4}},
                    ]
                }
            ),
            "spo2": _present_blob({"spo2": [{"value": {"avg": 96.7, "min": 93.5, "max": 99.8}}]}),
            "spo2_range": _present_blob(
                {
                    "spo2": [
                        {"value": {"avg": 96.0}},
                        {"value": {"avg": 97.0}},
                        {"value": {"avg": 98.0}},
                    ]
                }
            ),
        }
    )

    derived = payload["derived"]
    assert derived["brFullNight"] == 10.2
    assert derived["brDeepSleep"] == 10.9
    assert derived["brRemSleep"] == 11.3
    assert derived["brLightSleep"] == 9.8
    assert derived["spo2Avg"] == 96.7
    assert derived["spo2Avg7dAvg"] == 97.0
    assert round(derived["spo2AvgDeviationFrom7d"], 1) == -0.3


def test_build_feature_payload_reads_spo2_range_from_items_wrapper() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "spo2": _present_blob({"spo2": [{"value": {"avg": 96.7, "min": 93.5, "max": 99.8}}]}),
            "spo2_range": _present_blob(
                {
                    "items": [
                        {"dateTime": "2026-03-03", "value": {"avg": 95.0}},
                        {"dateTime": "2026-03-04", "value": {"avg": 96.0}},
                        {"dateTime": "2026-03-05", "value": {"avg": 97.0}},
                    ]
                }
            ),
        }
    )

    derived = payload["derived"]
    assert derived["spo2Avg7dAvg"] == 96.0
    assert round(derived["spo2AvgDeviationFrom7d"], 1) == 0.7


def test_build_feature_payload_extracts_latest_exercise_azm_from_zone_minutes() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={
            "latest_exercise": _present_blob(
                {
                    "activities": [
                        {
                            "activityName": "Run",
                            "startTime": "2026-03-05T11:30:00-05:00",
                            "duration": 1800000,
                            "steps": 3500,
                            "calories": 320,
                            "averageHeartRate": 141,
                            "activeZoneMinutes": {
                                "totalMinutes": 14,
                                "minutesInHeartRateZones": [
                                    {"type": "FAT_BURN", "minutes": 8},
                                    {"type": "CARDIO", "minutes": 4},
                                    {"type": "PEAK", "minutes": 2},
                                ],
                            },
                        }
                    ]
                }
            )
        },
        anchor_datetime=datetime(2026, 3, 5, 12, 0, tzinfo=UTC),
    )

    derived = payload["derived"]
    assert derived["lastExerciseType"] == "Run"
    assert derived["lastExerciseDurationMinutes"] == 30.0
    assert derived["lastExerciseSteps"] == 3500.0
    assert derived["lastExerciseCalories"] == 320.0
    assert derived["lastExerciseAvgHr"] == 141.0
    assert derived["lastExerciseAzmTotal"] == 14.0
    assert derived["lastExerciseAzmFatBurn"] == 8.0
    assert derived["lastExerciseAzmCardio"] == 4.0
    assert derived["lastExerciseAzmPeak"] == 2.0


def test_current_answers_and_unknown_client_fields_never_change_the_feature_payload() -> None:
    anchor = datetime(2026, 3, 5, 13, 30, tzinfo=UTC)
    inputs = {
        "timezone": "America/New_York",
        "lat": 42.36,
        "lon": -71.06,
        "doomscrollingScore": 0.3,
    }
    answers = {
        "moodCategory": "calm",
        "moodEmotion": "Relaxed",
        "pleasantness": 1,
        "activation": 2,
        "energy": 3,
        "stress": 4,
        "emotions": ["Tired"],
        "activity": "working",
        "social": "alone",
        "location": "home",
        "note": "synthetic only",
        "futureField": {"labels": [{"moodCategory": "calm"}]},
        "locationClusterKey": "synthetic only",
        "hourOfDay": {"note": "synthetic only"},
    }
    original = build_feature_payload(
        raw_fitbit_data={}, anchor_datetime=anchor, client_features=inputs
    )
    changed = build_feature_payload(
        raw_fitbit_data={}, anchor_datetime=anchor, client_features={**inputs, **answers}
    )
    assert json.dumps(changed) == json.dumps(original)
    assert "lat" not in changed["clientFeatures"]
    assert "lon" not in changed["clientFeatures"]
    assert changed["clientFeatures"]["hourOfDay"] == 8
    assert changed["derived"]["doomscrollingScore"] == 0.3


def test_precomputed_sections_and_recognized_keys_do_not_forward_nested_values() -> None:
    nested = {"note": "synthetic only"}
    payload = build_feature_payload(
        anchor_datetime=datetime(2026, 3, 5, 12, tzinfo=UTC),
        raw_fitbit_data={
            "steps": {"count": 0, "labels": [nested], "distance_km": nested},
            "sleep": {"total_sleep_minutes": 410, "moodEmotion": "synthetic only"},
            "heart_rate": {"avg_bpm": 71, "stress": 7, "min_bpm": "synthetic only"},
            "latest_exercise": {"activities": [{"activityName": nested, "startTime": nested}]},
        },
        client_features={"lat": nested, "lon": False, "doomscrollingScore": nested},
    )
    assert payload["steps"] == {"count": 0}
    assert payload["sleep"] == {"total_sleep_minutes": 410}
    assert payload["heart_rate"] == {"avg_bpm": 71}
    assert "synthetic only" not in json.dumps(payload)


def test_build_feature_payload_computes_context_from_location() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={},
        anchor_datetime=datetime(2026, 3, 5, 13, 30, tzinfo=UTC),
        client_features={
            "lat": 42.3601,
            "lon": -71.0589,
            "timezone": "America/New_York",
        },
    )

    derived = payload["derived"]
    assert derived["hourOfDay"] == 13
    assert derived["daylightNowFlag"] in {True, False}
    assert isinstance(derived["daylightMinsRemaining"], float)
    assert isinstance(derived["locationClusterKey"], str)
    assert derived["commuteFlag"] in {True, False}
    assert "missing_location_context" not in payload["notes"]


def test_build_feature_payload_adds_missing_location_context_note_when_lat_lon_absent() -> None:
    payload = build_feature_payload(
        raw_fitbit_data={},
        anchor_datetime=datetime(2026, 3, 5, 13, 30, tzinfo=UTC),
        client_features={"timezone": "America/New_York"},
    )

    assert "missing_location_context" in payload["notes"]


def _missing_blob(reason: str) -> dict[str, object]:
    return {
        "__missing": True,
        "reason": reason,
        "raw_status": 404,
        "payload": {},
    }


def _present_blob(payload: dict[str, object]) -> dict[str, object]:
    return {
        "__missing": False,
        "reason": None,
        "raw_status": 200,
        "payload": payload,
    }
