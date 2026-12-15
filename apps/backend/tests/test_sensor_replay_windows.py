"""Replay a partial sync across the New York spring clock change, then check stored results."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from app.db.models import MoodSnapshot
from app.db.session import _session_factory
from app.repositories.diary_repository import DiaryRepository
from app.repositories.wearable_repository import WearableRepository
from app.schemas.diary import CheckIn
from app.schemas.wearable import UNITS, WearableReading
from app.services.diary_service import DiaryService
from app.services.features.snapshot import VERSION, build_snapshot, predictors_for_entry
from app.services.fitbit_data_client import StaticFitbitPayloadClient, normalize_wearable_reading
from app.worker import process_pending_once, stored_window_extractor
from pydantic import ValidationError
from sqlalchemy import select

ZONE = ZoneInfo("America/New_York")
CUTOFF = datetime(2026, 3, 8, 7, 10, tzinfo=UTC)
OFFSETS = (-30, -24, -1, 0, 1)


def at(minutes: int) -> datetime:
    # Advance on the UTC timeline. 01:59 EST is followed by 03:00 EDT.
    return CUTOFF + timedelta(minutes=minutes)


def records(subject: str) -> list[dict[str, Any]]:
    base = dict(subject_id=subject, source="synthetic-watch", revision=1, time_zone=ZONE.key)

    def minute(signal: str, offset: int, value: int | None) -> dict[str, Any]:
        return dict(
            **base,
            record_id=f"{signal}-{offset}",
            signal=signal,
            unit=UNITS[signal],
            start_at=at(offset),
            end_at=at(offset + 1),
            available_at=at(offset + 1),
            value=value,
            missing_reason="gap" if value is None else None,
        )

    pulse = [minute("heart_rate", i, 90 + i) for i in range(-30, -6)]
    steps = [minute("steps", i, 0) for i in range(-24, 0)]
    night = dict(**base, signal="sleep", unit="minutes", is_main_sleep=True)
    prior = dict(
        **night,
        record_id="prior",
        start_at="2026-03-05T23:00:00-05:00",
        end_at="2026-03-06T07:00:00-05:00",
        available_at="2026-03-06T07:05:00-05:00",
        value=445,
    )
    # Four wall-clock hours span only three elapsed hours. The bad duration is
    # replaced just after the check-in, without rewriting the earlier result.
    invalid = dict(
        **night,
        record_id="overnight",
        start_at="2026-03-07T23:00:00-05:00",
        end_at="2026-03-08T03:00:00-04:00",
        available_at="2026-03-08T03:02:00-04:00",
        value=240,
    )
    corrected = dict(invalid, revision=2, available_at=at(1), value=170)
    return [
        corrected,
        *steps,
        minute("steps", -25, None),
        prior,
        *pulse,
        invalid,
        steps[0],
        pulse[0],
        dict(pulse[0], record_id="overlap"),
    ]


def replay(subject: str, rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    reader = StaticFitbitPayloadClient(readings=rows)
    return {
        i: build_snapshot(reader, subject_id=subject, observed_at=at(i).astimezone(ZONE))
        for i in OFFSETS
    }


def assert_windows(windows: dict[int, dict[str, Any]]) -> None:
    empty = windows[-30]
    assert empty["predictors"] == {}
    assert empty["analysis_eligible"] is False
    assert empty["missing_reason"] == "no_measurements"
    for key in ("heart_rate", "steps"):
        signal = empty["signals"][key]
        assert signal["missing_reason"] == "absent"
        assert signal["coverage"] == 0
        assert signal["value"] is signal["latest_at"] is signal["available_at"] is None

    gap = windows[-24]["signals"]["steps"]
    assert gap["value"] is None
    assert gap["observed_minutes"] == 0
    assert gap["missing_reason"] == "gap"
    assert gap["available_at"] == "2026-03-08T06:46:00Z"
    assert windows[-24]["ineligibility_reason"] == "no_usable_signals"

    # One minute apart, the pulse goes stale while step coverage reaches 80%.
    partial = windows[-1]
    assert partial["predictors"] == {"mean_heart_rate_bpm": 71.5}
    assert partial["signals"]["steps"]["observed_minutes"] == 23
    assert partial["signals"]["steps"]["missing_reason"] == "insufficient_coverage"
    current = windows[0]
    assert current["window_start"] == "2026-03-08T06:40:00Z"
    assert current["cutoff"] == "2026-03-08T07:10:00Z"
    assert current["predictors"] == {"steps_per_observed_minute": 0}
    steps, pulse = current["signals"]["steps"], current["signals"]["heart_rate"]
    assert steps["coverage"] == pulse["coverage"] == 0.8
    assert steps["observed_minutes"] == pulse["observed_minutes"] == 24
    assert steps["value"] == 0 and steps["missing_reason"] is None
    assert steps["latest_at"] == steps["available_at"] == current["cutoff"]
    assert pulse["value"] == 71.5 and pulse["missing_reason"] == "stale"
    assert pulse["latest_at"] == pulse["available_at"] == "2026-03-08T07:04:00Z"

    sleep = current["signals"]["sleep"]
    assert sleep["value"] is None and sleep["coverage"] == 0
    assert sleep["missing_reason"] == "malformed"
    assert sleep["available_at"] == "2026-03-08T07:02:00Z"
    assert sleep["bedtime"]["valid_nights"] == 1
    assert sleep["bedtime"]["stddev_minutes"] is None
    assert sleep["bedtime"]["missing_reason"] == "insufficient_nights"
    corrected = windows[1]["signals"]["sleep"]
    assert corrected["bedtime"]["valid_nights"] == 2
    assert corrected["bedtime"]["stddev_minutes"] == 0
    assert corrected["missing_reason"] is None
    assert windows[1]["predictors"] == {"steps_per_observed_minute": 0, "sleep_minutes": 170}


def test_replay_is_stable_across_order_duplicates_and_late_sleep_correction():
    rows = records("synthetic")
    invalid = next(r for r in rows if r["record_id"] == "overnight" and r["revision"] == 1)
    with pytest.raises(ValidationError, match="cannot exceed"):
        WearableReading.model_validate(invalid)
    windows = replay("synthetic", rows)
    assert_windows(windows)
    assert replay("synthetic", rows[::-1]) == windows
    before = replay("synthetic", [r for r in rows if r["revision"] == 1])
    assert all(before[i] == windows[i] for i in OFFSETS if i <= 0)


def test_persisted_windows_match_replay_and_preserve_every_answer(
    migrated_diary_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    factory = _session_factory()
    saved = {}
    with factory() as session:
        diary = DiaryService(DiaryRepository(session, owner), VERSION, clock=lambda: at(10))
        for i in OFFSETS:
            entry = CheckIn(
                client_event_id=uuid4(),
                source="personal",
                questionnaire_version="v1",
                time_zone=ZONE.key,
                observed_at=at(i),
                answered_at=at(i) + timedelta(seconds=15),
                pleasantness=5,
                activation=2,
                energy=3,
                stress=4,
            )
            saved[i] = diary.submit(entry)
            assert diary.submit(entry) == saved[i]

    rows = records(str(owner))
    with factory.begin() as session:
        readings = WearableRepository(session, owner)
        for row in reversed(rows):
            readings.add(normalize_wearable_reading(row))

    extract = stored_window_extractor(factory, version=VERSION)
    assert process_pending_once(session_factory=factory, diary_extractor=extract) == len(saved)
    assert process_pending_once(session_factory=factory, diary_extractor=extract) == 0
    with factory() as session:
        repo = DiaryRepository(session, owner)
        diary = DiaryService(repo, VERSION)
        snapshots = {s.entry_id: s for s in session.scalars(select(MoodSnapshot))}
        assert set(snapshots) == {entry.id for entry in saved.values()}
        stored = {}
        for i, answer in saved.items():
            assert diary.get(answer.id) == answer
            row = snapshots[answer.id]
            assert row.fulfilled_at is not None and row.extractor_version == VERSION
            stored[i] = row.data
            vector = predictors_for_entry(repo, answer.id)
            assert vector.model_dump(exclude_none=True) == row.data["predictors"]
        assert_windows(stored)
        assert stored == replay(str(owner), rows)
