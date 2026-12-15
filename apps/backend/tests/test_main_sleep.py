"""Only completed, known main sleep is eligible at observation start."""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import pytest
from app.schemas.wearable import WearableReading
from app.services.features.snapshot import MINUTE_VERSION, VERSION, build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient

CUTOFF = datetime(2026, 3, 8, 19, 0, 37, tzinfo=UTC)


def sleep(record: str, start: str, end: str, minutes: float | None, **changes) -> WearableReading:
    return WearableReading.model_validate(
        {
            "subject_id": "synthetic",
            "source": "watch",
            "record_id": record,
            "revision": 1,
            "signal": "sleep",
            "unit": "minutes",
            "value": minutes,
            "start_at": start,
            "end_at": end,
            "available_at": end,
            "time_zone": "America/New_York",
            "is_main_sleep": True,
            **changes,
        }
    )


def snapshot(rows: Iterable[WearableReading], at: datetime = CUTOFF, version: str = VERSION):
    return build_snapshot(
        StaticFitbitPayloadClient(readings=rows),
        subject_id="synthetic",
        observed_at=at,
        version=version,
    )


def test_latest_main_wins_in_either_order_and_midnight_bedtimes_stay_close():
    # The second session crosses the spring offset change. 8h asleep in 8h20 elapsed.
    six = sleep("six", "2026-03-06T23:50-05:00", "2026-03-07T06:30-05:00", 360)
    eight = sleep("eight", "2026-03-08T00:10-05:00", "2026-03-08T09:30-04:00", 480)
    nap = sleep("nap", "2026-03-08T13:00-04:00", "2026-03-08T14:00-04:00", 50, is_main_sleep=False)
    rows = [six, eight, nap, eight, eight.model_copy(update={"record_id": "copy"})]
    result = snapshot(rows)
    assert result == snapshot(reversed(rows)) == snapshot([eight, six])
    assert result["extractor_version"] == "diary-window-v2"
    assert result["predictors"] == {"sleep_minutes": 480}
    assert "missing_reason" not in result
    signal = result["signals"]["sleep"]
    assert signal["value"] == 480
    assert signal["wake_date"] == "2026-03-08"
    assert signal["time_zone"] == "America/New_York"
    assert signal["latest_at"] == signal["available_at"] == "2026-03-08T13:30:00Z"
    assert signal["bedtime"] == {
        "window_nights": 7,
        "valid_nights": 2,
        "minimum_nights": 2,
        "stddev_minutes": 10,
        "missing_reason": None,
    }


def test_multiple_mains_on_one_wake_date_use_latest_end_then_source_and_record_id():
    start = "2026-03-07T22:00-05:00"
    end = "2026-03-08T08:00-04:00"
    rows = [
        sleep("first", start, "2026-03-08T07:30-04:00", 480),
        sleep("b", start, end, 430, source="band"),
        sleep("a", start, end, 410, source="band"),
        sleep("a", start, end, 450),
    ]
    result = snapshot(rows)
    assert result == snapshot(reversed(rows))
    assert result["predictors"] == {"sleep_minutes": 410}
    signal = result["signals"]["sleep"]
    assert signal["source"] == "band"
    assert signal["bedtime"]["valid_nights"] == 1
    assert signal["bedtime"]["stddev_minutes"] is None
    assert signal["bedtime"]["missing_reason"] == "insufficient_nights"


def test_availability_and_latest_visible_revision_use_the_exact_cutoff():
    main = sleep("id", "2026-03-08T11:00Z", CUTOFF.isoformat(), 440)
    later = CUTOFF + timedelta(microseconds=1)
    correction = main.model_copy(update={"revision": 2, "available_at": later, "value": 410})
    nap = main.model_copy(
        update={
            "revision": 3,
            "available_at": CUTOFF + timedelta(seconds=1),
            "is_main_sleep": False,
        }
    )
    rows = [correction, nap, main]
    assert snapshot(rows, CUTOFF - timedelta(microseconds=1))["predictors"] == {}
    assert snapshot(rows)["predictors"] == {"sleep_minutes": 440}
    assert snapshot(rows, later)["predictors"] == {"sleep_minutes": 410}
    assert snapshot(rows, nap.available_at)["predictors"] == {}
    assert snapshot([main], CUTOFF + timedelta(days=1))["predictors"] == {}
    assert snapshot([main], CUTOFF + timedelta(days=1, seconds=-1))["predictors"] == {
        "sleep_minutes": 440
    }


def test_seven_local_wake_dates_do_not_extend_across_missing_nights():
    # Both the start and wake dates in Tokyo differ from the UTC dates.
    def tokyo(day: int) -> WearableReading:
        return sleep(
            str(day),
            f"2026-03-{day:02}T00:15+09:00",
            f"2026-03-{day:02}T07:00+09:00",
            370,
            time_zone="Asia/Tokyo",
        )

    result = snapshot([tokyo(1), tokyo(2), tokyo(8)])
    signal = result["signals"]["sleep"]
    assert signal["wake_date"] == "2026-03-08"
    assert signal["latest_at"] == "2026-03-07T22:00:00Z"
    assert signal["bedtime"]["valid_nights"] == 2
    assert signal["bedtime"]["stddev_minutes"] == 0
    stale = snapshot([tokyo(1), tokyo(2), tokyo(8)], CUTOFF + timedelta(days=1))
    assert stale["signals"]["sleep"]["bedtime"]["valid_nights"] == 1
    assert stale["predictors"] == {}


def test_empty_nap_unavailable_wrong_owner_and_zero_duration_are_not_measurements():
    times = "2026-03-08T04:00Z", "2026-03-08T11:00Z"
    rows = [
        sleep("nap", *times, 60, is_main_sleep=False),
        sleep("late", *times, 300, available_at=CUTOFF + timedelta(seconds=1)),
        sleep("other", *times, 300, subject_id="other"),
        sleep("zero", *times, 0),
    ]
    empty = snapshot([])
    assert snapshot(rows) == empty
    assert empty["predictors"] == {}
    assert empty["missing_reason"] == "no_measurements"
    assert empty["signals"]["sleep"]["value"] is None
    assert empty["signals"]["sleep"]["bedtime"]["valid_nights"] == 0


def test_original_extractor_does_not_emit_sleep_or_accept_unrecognized_versions():
    main = sleep("main", "2026-03-08T04:00Z", "2026-03-08T11:00Z", 400)
    old = snapshot([main], version=MINUTE_VERSION)
    assert old["extractor_version"] == "diary-window-v1"
    assert set(old["signals"]) == {"steps", "heart_rate"}
    assert old["predictors"] == {}
    with pytest.raises(ValueError, match="Unknown"):
        snapshot([main], version="unknown")


def test_explicit_missing_sleep_keeps_the_reason_without_masking_a_valid_night():
    times = "2026-03-08T04:00Z", "2026-03-08T11:00Z"
    denied = sleep("unavailable", *times, None, is_main_sleep=None, missing_reason="denied")
    result = snapshot([denied])
    assert result["signals"]["sleep"]["missing_reason"] == "denied"
    assert result["signals"]["sleep"]["bedtime"]["valid_nights"] == 0
    assert result["predictors"] == {}
    main = sleep("main", *times, 360)
    assert snapshot([denied, main]) == snapshot([main])
