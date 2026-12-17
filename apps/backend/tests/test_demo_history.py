"""Walkthrough fixtures retain real diary semantics and a strict database boundary."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from app import demo
from app.db.session import _session_factory
from app.demo.history import seed_history
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import Correction
from app.schemas.predictors import VERSION
from app.services.diary_service import DiaryService
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

NOW = datetime(2027, 1, 10, 0, 35, tzinfo=UTC)


@pytest.mark.parametrize("database", [None, "mood", "mood_demo", "mood_demo_walkthrough_other"])
def test_refuses_other_databases_before_writing(database: str | None) -> None:
    session = Mock(spec=Session)
    session.scalar.return_value = database
    with pytest.raises(RuntimeError, match="mood_demo_walkthrough"):
        seed_history(session, owner_id=demo.OWNER_ID, now=NOW)
    assert "current_database()" in str(session.scalar.call_args.args[0])
    session.execute.assert_not_called()
    session.add.assert_not_called()


def test_refuses_other_owners_before_writing() -> None:
    session = Mock(spec=Session)
    session.scalar.return_value = demo.DEMO_DATABASE
    with pytest.raises(ValueError, match="owner"):
        seed_history(session, owner_id=uuid4(), now=NOW)
    session.execute.assert_not_called()
    session.add.assert_not_called()


def test_walkthrough_history_and_restarts(
    migrated_diary_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Run against pytest's unique, disposable database, never a running demo.
    factory = _session_factory()
    with factory.begin() as session, pytest.raises(RuntimeError, match="mood_demo_walkthrough"):
        seed_history(session, owner_id=demo.OWNER_ID, now=NOW)
    monkeypatch.setattr(demo, "DEMO_DATABASE", make_url(migrated_diary_database).database)
    with factory.begin() as session:
        assert seed_history(session, owner_id=demo.OWNER_ID, now=NOW)

    with factory() as session:
        service = DiaryService(DiaryRepository(session, demo.OWNER_ID), VERSION, lambda: NOW)
        entries = service.history(100, 0)
        assert len(entries) == 25
        assert entries[0].observed_at - entries[-1].observed_at == timedelta(days=31)
        tired, relaxed, legacy, partial, cheerful = entries[:5]
        assert (tired.activation, tired.energy) == (6, 2)
        assert (relaxed.activation, relaxed.energy) == (2, 6)
        assert legacy.eligibility == "legacy" and legacy.label_category_key == "calm"
        assert legacy.pleasantness is legacy.activation is legacy.energy is legacy.stress is None
        assert partial.eligibility == "incomplete" and partial.source == "personal"
        assert partial.pleasantness is partial.stress is None
        for days, expected in ((7, 5), (14, 10), (30, 22)):
            summary = service.summary(end_date=NOW.date(), days=days, time_zone="UTC")
            assert len({row.local_date for row in summary.rows if row.schema_version}) == expected

        skipped = {p.prompt_id for p in service.review_prompts().rows if p.status == "skipped"}
        assert len(skipped) == 2
        assert skipped.isdisjoint(entry.prompt_id for entry in entries)
        assert service.snapshot(partial.id).status == "missing"
        assert service.snapshot(relaxed.id).signals.steps.value == 0
        pair = service.snapshots(cheerful.id)
        assert pair.real_time.signals.steps.value is None
        assert pair.completed.signals.steps.value > 0
        assert pair.completed.signals.steps.available_at > pair.observed_at

    with factory() as session:
        service = DiaryService(DiaryRepository(session, demo.OWNER_ID), VERSION, lambda: NOW)
        service.correct(relaxed.id, Correction(expected_revision=1, energy=4))
        service.delete(tired.id)
    with factory.begin() as session:
        assert not seed_history(session, owner_id=demo.OWNER_ID, now=NOW + timedelta(days=2))
        service = DiaryService(DiaryRepository(session, demo.OWNER_ID), VERSION)
        remaining = service.history(100, 0)
        assert len(remaining) == 24
        assert (remaining[0].id, remaining[0].revision, remaining[0].energy) == (relaxed.id, 2, 4)
