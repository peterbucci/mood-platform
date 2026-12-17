"""Only the owner's original saved measurements contribute to diary watch coverage."""

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from app.db.models import MoodEntry, MoodSnapshot, User
from app.db.session import _session_factory
from app.dependencies import get_diary_service
from app.main import app
from app.repositories.diary_repository import DiaryRepository
from app.schemas.predictors import VERSION
from app.services.diary_service import DiaryService
from owner_client import owner_client
from sqlalchemy import event

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/utils/fixtures/wearableSignals.json"
PATH = "/diary/watch-coverage"
PARAMS = {"days": 7, "end_date": "2026-01-15", "time_zone": "America/New_York"}
CUTOFF = datetime(2026, 1, 15, 10, tzinfo=UTC)


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/watch_coverage_test")
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    repository = Mock(spec_set=DiaryRepository)
    service = DiaryService(repository, "different-extractor")
    monkeypatch.setitem(app.dependency_overrides, get_diary_service, lambda: service)
    return repository


def test_owner_only_local_calendar_and_empty_range(repo: Mock) -> None:
    with owner_client(app) as client:
        assert client.get(PATH, params=PARAMS, headers={"Authorization": ""}).status_code == 401
        for invalid in ({"days": 10}, {"time_zone": "No/Zone"}, {"end_date": "2026-02-29"}):
            assert client.get(PATH, params=PARAMS | invalid).status_code == 422
        repo.watch_coverage_rows.assert_not_called()
        repo.watch_coverage_rows.return_value = []
        response = client.get(PATH, params=PARAMS | {"days": 14, "end_date": "2026-03-08"})
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "start_date": "2026-02-23",
            "end_date": "2026-03-08",
            "time_zone": "America/New_York",
            "total": 0,
            "steps": 0,
            "heart_rate": 0,
            "sleep": 0,
            "pending": 0,
        }
        repo.watch_coverage_rows.assert_called_once_with(
            datetime(2026, 2, 23, 5, tzinfo=UTC), datetime(2026, 3, 9, 4, tzinfo=UTC)
        )


def test_coverage_displays_zero_and_partial_readings_without_counting_late_data(repo: Mock) -> None:
    examples = json.loads(FIXTURE.read_text(encoding="utf-8"))
    current, missing = examples["current"], examples["missing"]
    partial = deepcopy(current)
    partial["signals"]["heart_rate"] = missing["signals"]["heart_rate"]
    del partial["predictors"]["mean_heart_rate_bpm"]
    late = deepcopy(current)
    late["signals"]["steps"]["available_at"] = "2026-01-15T10:01:00Z"
    original = {
        "cutoff": CUTOFF,
        "schema_version": 1,
        "retrospective": False,
        "extractor_version": VERSION,
        "fulfilled_at": CUTOFF + timedelta(minutes=5),
        "data": partial,
        "completed_data": current,
        "preview": current,
    }
    repo.watch_coverage_rows.return_value = [
        original,
        original | {"data": missing},
        original | {"data": late},
        original | {"data": {"signals": current["signals"]}},
        original | {"data": None, "fulfilled_at": None},
        original | {"cutoff": CUTOFF + timedelta(minutes=1)},
        original | {"extractor_version": None, "data": None, "fulfilled_at": None},
    ]
    with owner_client(app) as client:
        result = client.get(PATH, params=PARAMS | {"days": 30})
        assert result.status_code == 200
        assert result.json() == {
            "start_date": "2025-12-17",
            "end_date": "2026-01-15",
            "time_zone": "America/New_York",
            "total": 7,
            "steps": 1,
            "heart_rate": 0,
            "sleep": 1,
            "pending": 1,
        }


def test_one_query_for_all_owner_check_ins_including_missing_snapshots(
    migrated_diary_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, other = uuid4(), uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    start = datetime(2026, 1, 9, 5, tzinfo=UTC)
    end = datetime(2026, 1, 16, 5, tzinfo=UTC)
    tick = timedelta(microseconds=1)

    def entry(instant: datetime, user: UUID = owner) -> MoodEntry:
        return MoodEntry(
            id=uuid4(),
            user_id=user,
            schema_version=1,
            entry_at=instant,
            answered_at=instant,
            time_zone="Asia/Taipei",
            questionnaire_version="v1",
            client_event_id=uuid4(),
            source="personal",
            clock_quality="unknown",
            stress=4,
        )

    supported, pending, foreign = entry(CUTOFF), entry(start), entry(CUTOFF, other)
    factory = _session_factory()
    with factory.begin() as session:
        session.add_all([User(id=owner), User(id=other)])
        session.flush()
        session.add_all(
            [
                supported,
                pending,
                foreign,
                entry(start - tick),
                entry(end),
                *[entry(end - tick) for _ in range(101)],
                MoodEntry(
                    user_id=owner,
                    entry_at=CUTOFF,
                    label_category_key="calm",
                    label_emotion="Quiet",
                ),
            ]
        )
        session.flush()
        current = json.loads(FIXTURE.read_text(encoding="utf-8"))["current"]
        for check_in in (supported, foreign):
            session.add(
                MoodSnapshot(
                    entry_id=check_in.id,
                    extractor_version=VERSION,
                    fulfilled_at=end + tick,
                    data=current,
                )
            )
        session.add(MoodSnapshot(entry_id=supported.id, extractor_version="old"))
        session.add(MoodSnapshot(entry_id=pending.id, extractor_version=VERSION))
        engine = session.get_bind()

    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.lower())

    with owner_client(app) as client:
        event.listen(engine, "before_cursor_execute", record)
        try:
            response = client.get(PATH, params=PARAMS)
        finally:
            event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200
    assert response.json() == {
        "start_date": "2026-01-09",
        "end_date": "2026-01-15",
        "time_zone": "America/New_York",
        "total": 103,
        "steps": 1,
        "heart_rate": 1,
        "sleep": 1,
        "pending": 1,
    }
    (query,) = statements
    assert "mood_snapshots" in query
    assert all(
        field not in query for field in ("mood_completions", ".stress", ".note", ".emotions")
    )
