"""The walkthrough must never modify a real diary or learn from late arrivals."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from app import demo
from app.db.session import _session_factory
from app.demo import OWNER_ID
from app.demo.enrichment import DELAY, DemoDiaryService, _trace, process_pending
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import CheckIn, Correction
from app.schemas.predictors import COMPLETION_WINDOW, VERSION
from app.services.diary_service import DiaryService, MissingEntry
from app.services.features.snapshot import build_completed_snapshot, build_snapshot
from sqlalchemy.engine import make_url

OBSERVED = datetime(2026, 2, 12, 15, 10, 42, tzinfo=UTC)
SAVED = OBSERVED + timedelta(seconds=12)


def test_demo_worker_and_display_require_the_connected_demo_database():
    session = Mock()
    session.scalar.return_value = "mood"
    with pytest.raises(RuntimeError, match="mood_demo_walkthrough"):
        process_pending(session, owner_id=OWNER_ID, now=SAVED)
    with pytest.raises(RuntimeError, match="mood_demo_walkthrough"):
        DemoDiaryService(DiaryRepository(session, OWNER_ID), VERSION).readings(uuid4())
    session.execute.assert_not_called()


def test_late_trace_uses_completed_minutes_and_the_original_cutoff():
    trace = _trace(OWNER_ID, OBSERVED, "late")
    args = dict(subject_id=str(OWNER_ID), observed_at=OBSERVED)
    original = build_snapshot(trace, **args)
    assert "steps_per_observed_minute" not in original["predictors"]
    assert original["signals"]["heart_rate"]["observed_minutes"] == 30
    assert original["signals"]["sleep"]["source"] == "demo"
    later = build_completed_snapshot(trace, **args, availability_cutoff=OBSERVED + DELAY)
    assert later["signals"]["steps"]["observed_minutes"] == 30
    assert later["signals"]["steps"]["value"] > 0
    assert later["window_end"] == original["window_end"] == "2026-02-12T15:10:00Z"
    assert build_snapshot(trace, **args) == original


def test_delayed_demo_preview_and_finalization_keep_the_initial_record(
    migrated_diary_database, monkeypatch
):
    monkeypatch.setattr(demo, "DEMO_DATABASE", make_url(migrated_diary_database).database)
    factory = _session_factory()
    event = CheckIn(
        questionnaire_version="v1",
        client_event_id=uuid4(),
        observed_at=OBSERVED,
        answered_at=SAVED,
        time_zone="UTC",
        source="personal",
        energy=4,
    )
    with factory() as session:
        service = DemoDiaryService(DiaryRepository(session, OWNER_ID), VERSION, clock=lambda: SAVED)
        entry = service.submit(event)
        pending = service.readings(entry.id)
        assert pending.status == "pending"
        assert pending.watch_status["steps"].state == "waiting"

    ready = SAVED + DELAY
    with factory.begin() as session:
        assert process_pending(session, owner_id=uuid4(), now=ready) == 0
        assert process_pending(session, owner_id=OWNER_ID, now=ready - timedelta(seconds=1)) == 0
        assert process_pending(session, owner_id=OWNER_ID, now=ready) == 1

    with factory() as session:
        repo = DiaryRepository(session, OWNER_ID)
        service = DemoDiaryService(repo, VERSION, clock=lambda: ready)
        original = service.snapshot(entry.id)
        assert original.status == "partial" and original.signals.steps.value is None
        assert service.snapshots(entry.id).completed.status == "pending"
        display = service.latest_readings()
        assert display.status == "available" and display.cutoff == OBSERVED
        assert display.watch_status["steps"].received_later
        assert not display.watch_status["heart_rate"].received_later
        # Only the isolated display opts into synthetic previews.
        assert DiaryService(repo, VERSION).readings(entry.id).signals.steps.value is None
        with pytest.raises(MissingEntry):
            DemoDiaryService(DiaryRepository(session, uuid4()), VERSION).readings(entry.id)
    with factory() as session:
        service = DemoDiaryService(DiaryRepository(session, OWNER_ID), VERSION, clock=lambda: ready)
        assert service.correct(entry.id, Correction(expected_revision=1, energy=6)).revision == 2
    deadline = OBSERVED + COMPLETION_WINDOW
    with factory.begin() as session:
        assert process_pending(session, owner_id=OWNER_ID, now=ready) == 0
        assert process_pending(session, owner_id=OWNER_ID, now=deadline) == 1
    with factory() as session:
        service = DemoDiaryService(
            DiaryRepository(session, OWNER_ID), VERSION, clock=lambda: deadline
        )
        assert service.snapshot(entry.id) == original
        assert service.snapshots(entry.id).completed.status == "available"
        assert service.readings(entry.id) == display
        assert process_pending(session, owner_id=OWNER_ID, now=deadline) == 0
