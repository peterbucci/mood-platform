"""Use a disposable PostgreSQL diary to distinguish observation, answer and upload times."""

from datetime import UTC, datetime, timedelta
from typing import Never
from uuid import uuid4

import httpx
import pytest
from app.db.models import MoodSnapshot
from app.db.session import _session_factory
from app.repositories.diary_repository import DiaryRepository
from app.repositories.wearable_repository import WearableRepository
from app.schemas.diary import CheckIn
from app.schemas.prompts import PromptEvent, PromptSync
from app.schemas.wearable import WearableReading
from app.services.diary_service import DiaryService
from app.services.features.snapshot import MINUTE_VERSION, VERSION
from app.services.fitbit_data_client import FitbitSignalPullClient
from app.worker import process_pending_once, stored_window_extractor
from sqlalchemy import select


def test_stored_worker_uses_observation_start_after_offline_upload(
    migrated_diary_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args, **kwargs) -> Never:
        pytest.fail("The snapshot worker attempted a provider request")

    monkeypatch.setattr(FitbitSignalPullClient, "__init__", forbidden)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)
    owner, prompt_id = uuid4(), uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    factory = _session_factory()

    def at(minutes: int) -> datetime:
        return datetime(2026, 1, 15, 10, tzinfo=UTC) + timedelta(minutes=minutes)

    with factory() as session:
        diary = DiaryService(DiaryRepository(session, owner), VERSION, clock=lambda: at(15))
        prompt = PromptEvent(
            prompt_id=prompt_id,
            window=1,
            scheduled_at=at(-10),
            started_at=at(0),
            time_zone="UTC",
            questionnaire_version="v1",
        )
        diary.sync_prompts(PromptSync(device_time=at(15), events=[prompt]))
        answers = dict(
            questionnaire_version="v1",
            time_zone="UTC",
            clock_quality="trusted",
            activation=5,
            pleasantness=6,
            energy=1,
            stress=3,
        )
        first = diary.submit(
            CheckIn(
                client_event_id=uuid4(),
                source="prompt",
                prompt_id=prompt_id,
                observed_at=at(0),
                answered_at=at(3),
                **answers,
            )
        )
        second = diary.submit(
            CheckIn(
                client_event_id=uuid4(),
                source="personal",
                observed_at=at(5),
                answered_at=at(6),
                **answers,
            )
        )
        retrospective = diary.submit(
            CheckIn(
                client_event_id=uuid4(),
                source="retrospective",
                observed_at=at(5),
                answered_at=at(14),
                **answers,
            )
        )
        assert first.received_at == second.received_at == at(15)

    with factory.begin() as session:
        readings = WearableRepository(session, owner)
        watch = dict(subject_id=str(owner), source="synthetic-watch", revision=1, time_zone="UTC")
        # The night ended at 07:00 but synced during the first answer, after observation.
        readings.add(
            WearableReading(
                **watch,
                record_id="overnight",
                signal="sleep",
                unit="minutes",
                value=450,
                start_at=at(-660),
                end_at=at(-180),
                is_main_sleep=True,
                available_at=at(2),
            )
        )
        # One sample arrived before either check-in, one between them and one
        # after both answers but before the phone came back online.
        for minute, received, bpm in [(-2, -1, 70), (-5, 2, 90), (-1, 9, 120)]:
            readings.add(
                WearableReading(
                    **watch,
                    record_id=f"pulse-{minute}",
                    signal="heart_rate",
                    unit="bpm",
                    value=bpm,
                    start_at=at(minute),
                    available_at=at(received),
                )
            )
        # At 10:05 steps pass coverage for the personal check-in. The retrospective
        # entry shares that exact cutoff, so missing data cannot explain its exclusion.
        for minute in range(-19, 5):
            readings.add(
                WearableReading(
                    **watch,
                    record_id=f"steps-{minute}",
                    signal="steps",
                    unit="steps",
                    value=3,
                    start_at=at(minute),
                    end_at=at(minute + 1),
                    available_at=at(minute + 1),
                )
            )

    extract = stored_window_extractor(factory, version=VERSION)
    assert process_pending_once(session_factory=factory, diary_extractor=extract) == 3
    assert process_pending_once(session_factory=factory, diary_extractor=extract) == 0
    with factory() as session:
        snapshots = {
            row.entry_id: row.data
            for row in session.scalars(select(MoodSnapshot).filter_by(extractor_version=VERSION))
        }

    morning, later = snapshots[first.id], snapshots[second.id]
    assert morning["cutoff"] == "2026-01-15T10:00:00Z"
    assert morning["signals"]["heart_rate"]["value"] == 70
    assert morning["signals"]["heart_rate"]["observed_minutes"] == 1
    assert later["signals"]["heart_rate"]["value"] == 80
    assert later["signals"]["heart_rate"]["observed_minutes"] == 2
    assert morning["signals"]["sleep"]["value"] is None
    assert morning["signals"]["sleep"]["missing_reason"] == "absent"
    assert later["signals"]["sleep"]["value"] == 450
    assert morning["predictors"] == {}
    assert later["predictors"] == {"steps_per_observed_minute": 3, "sleep_minutes": 450}
    assert snapshots[retrospective.id]["signals"]["sleep"] == later["signals"]["sleep"]
    assert snapshots[retrospective.id]["analysis_eligible"] is False
    assert snapshots[retrospective.id]["predictors"] == {}
    assert extract(owner, first.observed_at) == morning

    extract_v1 = stored_window_extractor(factory, version=MINUTE_VERSION)
    minute_only = extract_v1(owner, second.observed_at)
    assert minute_only["extractor_version"] == MINUTE_VERSION
    assert "sleep" not in minute_only["signals"]
    assert minute_only["predictors"] == {"steps_per_observed_minute": 3}
