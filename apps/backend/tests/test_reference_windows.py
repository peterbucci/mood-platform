from datetime import UTC, datetime

import pytest
from app.services.features.reference_windows import reference_windows, usable_clock_window
from app.services.features.windows import completed_window

ZONE = "America/New_York"


def test_match_local_midnight_across_short_day_preserving_freshness_clock():
    # 00:12 in New York. The saved instant's own offset need not match the study zone.
    observed_at = datetime.fromisoformat("2026-03-09T09:57:07.123456+05:45")
    yesterday, earlier = reference_windows(observed_at, ZONE, 2)
    assert yesterday == datetime(2026, 3, 8, 5, 12, 7, 123456, tzinfo=UTC)
    assert earlier == datetime(2026, 3, 7, 5, 12, 7, 123456, tzinfo=UTC)
    assert yesterday.tzinfo is UTC
    assert completed_window(yesterday, 30) == (
        datetime(2026, 3, 8, 4, 42, tzinfo=UTC),
        datetime(2026, 3, 8, 5, 12, tzinfo=UTC),
    )


def test_same_instant_matches_different_windows_across_fall_back_by_zone():
    observed_at = datetime(2026, 11, 2, 17, 0, tzinfo=UTC)
    assert reference_windows(observed_at, ZONE, 2) == (
        datetime(2026, 11, 1, 17, 0, tzinfo=UTC),
        datetime(2026, 10, 31, 16, 0, tzinfo=UTC),
    )
    assert reference_windows(observed_at, "Asia/Taipei", 2)[1] == datetime(
        2026, 10, 31, 17, 0, tzinfo=UTC
    )


@pytest.mark.parametrize(
    "observed_at",
    [
        "2026-03-09T06:15:00Z",  # 02:15 did not exist yesterday
        "2026-03-09T07:15:00Z",  # 03:15 exists but the clock jumped in the window
        "2026-11-02T06:30:00Z",  # 01:30 occurred twice yesterday
        "2026-11-02T07:15:00Z",  # 02:15 is unique but the window includes repeated minutes
    ],
)
def test_an_invalid_clock_window_costs_one_day_without_extending_the_lookback(observed_at):
    instant = datetime.fromisoformat(observed_at)
    assert usable_clock_window(instant, ZONE)
    anchors = reference_windows(instant, ZONE, 7)
    assert len(anchors) == 7
    assert anchors[0] is None
    assert all(anchor is not None and anchor < instant for anchor in anchors[1:])


def test_skipped_calendar_date_cannot_duplicate_the_current_or_previous_window():
    # Samoa moved across the date line, skipping December 30.
    observed_at = datetime(2011, 12, 30, 22, tzinfo=UTC)
    assert reference_windows(observed_at, "Pacific/Apia", 2) == (
        None,
        datetime(2011, 12, 29, 22, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    "instant, usable",
    [
        ("2026-03-08T07:29:59Z", False),
        ("2026-03-08T07:30:00Z", True),
        ("2026-11-01T05:59:59Z", False),  # first occurrence
        ("2026-11-01T06:59:59Z", False),  # second occurrence
        ("2026-11-01T07:29:59Z", False),
        ("2026-11-01T07:30:00Z", True),
    ],
)
def test_current_window_must_also_be_unambiguous(instant, usable):
    assert usable_clock_window(datetime.fromisoformat(instant), ZONE) is usable


def test_reject_implicit_zone_or_empty_lookback():
    with pytest.raises(ValueError, match="offset-aware"):
        reference_windows(datetime(2026, 1, 1), ZONE, 7)
    instant = datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="IANA"):
        usable_clock_window(instant, "unknown/zone")
    with pytest.raises(ValueError, match="positive"):
        reference_windows(instant, ZONE, 0)
