"""Contract checks for synthetic readings, independent of the diary and provider settings."""

from datetime import UTC, datetime

import pytest
from app.schemas.wearable import WearableQuery, WearableReading
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from app.settings import ProviderConfigurationError
from pydantic import ValidationError

START = "2026-01-15T09:30:00-05:00"
END = "2026-01-15T10:00:00-05:00"
SYNC = "2026-01-15T10:02:00-05:00"


def reading(**changes) -> WearableReading:
    return WearableReading.model_validate(
        {
            "subject_id": "a",
            "source": "watch",
            "record_id": "sample",
            "revision": 1,
            "signal": "heart_rate",
            "unit": "bpm",
            "value": 72,
            "start_at": START,
            "available_at": END,
            "time_zone": "America/New_York",
            **changes,
        }
    )


def query(**changes) -> WearableQuery:
    return WearableQuery.model_validate(
        {
            "subject_id": "a",
            "signals": ["heart_rate"],
            "start": START,
            "end": END,
            "as_of": END,
            **changes,
        }
    )


def test_scoped_read_distinguishes_sources_signals_and_owners_with_reused_ids():
    pulse = reading()
    other_source = reading(source="band", value=69)
    other_owner = reading(subject_id="b", value=80)
    zero = reading(signal="steps", unit="steps", end_at=END, value=0)
    outside = reading(record_id="before", start_at="2026-01-14T09:30:00-05:00")
    client = StaticFitbitPayloadClient(readings=[pulse, other_owner, zero, other_source, outside])
    assert client.read(query()) == (other_source, pulse)
    assert client.read(query(subject_id="b")) == (other_owner,)
    assert client.read(query(subject_id="unknown")) == ()
    assert client.read(query(signals=[])) == ()
    assert client.read(query(signals=["steps"])) == (zero,)
    assert pulse.start_at == datetime(2026, 1, 15, 14, 30, tzinfo=UTC)
    assert pulse.time_zone == "America/New_York"


def test_points_are_half_open_and_buckets_must_fit_even_after_a_later_sync():
    lower = reading()
    upper = reading(record_id="upper", start_at=END)
    whole = reading(record_id="bucket", end_at=END)
    partial = reading(record_id="partial", start_at="2026-01-15T14:29:00Z", end_at=END)
    unfinished = reading(record_id="unfinished", end_at=SYNC, available_at=SYNC)
    client = StaticFitbitPayloadClient(readings=[lower, upper, partial, whole, unfinished])
    assert client.read(query(as_of=SYNC)) == (whole, lower)


def test_sleep_uses_end_time_across_midnight_and_keeps_main_sleep_status():
    night = reading(
        signal="sleep",
        unit="minutes",
        value=400,
        is_main_sleep=True,
        start_at="2026-01-14T23:30:00-05:00",
        end_at="2026-01-15T07:00:00-05:00",
    )
    client = StaticFitbitPayloadClient(readings=[night])
    assert client.read(
        query(signals=["sleep"], start="2026-01-15T00:00:00-05:00", end=night.end_at)
    ) == (night,)
    assert client.read(query(signals=["sleep"], start=night.end_at)) == ()


def test_late_correction_and_repeat_are_order_independent_and_preserve_history():
    original = reading()
    repeat = reading(available_at="2026-01-15T17:00:00Z")
    correction = reading(value=71, revision=2, available_at=SYNC)
    late = reading(record_id="late", start_at="2026-01-15T09:55:00-05:00", available_at=SYNC)
    rows = [repeat, original, late, correction]
    for inputs in (rows, reversed(rows)):
        client = StaticFitbitPayloadClient(readings=inputs)
        assert client.read(query()) == (original,)
        assert client.read(query(as_of=SYNC)) == (correction, late)
        assert client.read(query(as_of="2026-01-15T18:00:00Z")) == (correction, late)
        assert client.read(query()) == (original,)


def test_corrected_time_does_not_resurrect_an_older_in_window_revision():
    moved = reading(revision=2, start_at=END, available_at=SYNC)
    client = StaticFitbitPayloadClient(readings=[reading(), moved])
    assert client.read(query(as_of=SYNC)) == ()
    assert client.read(query()) == (reading(),)


def test_conflicting_copies_of_one_revision_fail_explicitly():
    with pytest.raises(ValueError, match="Conflicting"):
        StaticFitbitPayloadClient(readings=[reading(), reading(value=75, available_at=SYNC)])


def test_explicit_empty_fixture_never_uses_legacy_data(monkeypatch):
    monkeypatch.setenv("FITBIT_STATIC_PAYLOAD", '{"steps": 123}')
    client = StaticFitbitPayloadClient(readings=[])
    assert client.read(query()) == ()
    assert client.fetch_user_data(user_id="a") == {}
    with pytest.raises(ProviderConfigurationError, match="explicit readings"):
        StaticFitbitPayloadClient().read(query())


@pytest.mark.parametrize(
    "changes",
    [
        {"start_at": "2026-01-15T09:30:00"},
        {"available_at": "2026-01-14T12:00:00Z"},
        {"end_at": START},
        {"end_at": SYNC},
        {"time_zone": "Invalid/Zone"},
        {"unit": "minutes"},
        {"revision": 0},
        {"source": ""},
        {"value": None},
        {"value": float("nan")},
        {"value": True},
        {"missing_reason": "denied"},
        {"signal": "sleep", "unit": "minutes", "is_main_sleep": True},
    ],
)
def test_invalid_measurements_are_rejected(changes):
    with pytest.raises(ValidationError):
        reading(**changes)


@pytest.mark.parametrize(
    "changes",
    [
        {"as_of": "2026-01-15T10:00:00"},
        {"start": END},
        {"signals": ["unknown"]},
    ],
)
def test_invalid_query_is_not_silently_broadened(changes):
    with pytest.raises(ValidationError):
        query(**changes)
