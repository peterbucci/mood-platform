"""Keep the offline feature join on one owner's original, versioned snapshots."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from app.db.session import _session_factory
from app.repositories.diary_repository import DiaryRepository
from app.repositories.wearable_repository import WearableRepository
from app.schemas.diary import CheckIn
from app.schemas.predictors import VERSION
from app.schemas.wearable import GOOGLE_WEARABLES_SOURCE, WearableReading
from app.services.diary_service import DiaryService
from app.services.features.baseline_export import baseline_export
from app.services.features.snapshot import build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient

NOW = datetime(2026, 1, 21, 10, tzinfo=UTC)
STUDY = {"study_start": NOW - timedelta(days=20), "study_zone": "UTC"}


def night(subject: str, source: str, days_ago: int) -> WearableReading:
    day = NOW - timedelta(days=days_ago)
    return WearableReading(
        subject_id=subject,
        source=source,
        record_id=f"main-{days_ago}",
        revision=1,
        time_zone="UTC",
        signal="sleep",
        unit="minutes",
        start_at=day - timedelta(hours=9),
        end_at=day - timedelta(hours=1),
        available_at=day,
        value=360 if days_ago else 420,
        is_main_sleep=True,
    )


def snapshot(source: str | None = "synthetic-watch") -> dict[str, object]:
    rows = [night("synthetic", source, 0)] if source else []
    return build_snapshot(
        StaticFitbitPayloadClient(readings=rows), subject_id="synthetic", observed_at=NOW
    )


def test_export_keeps_selection_order_and_missingness_separate_from_model_columns():
    repo = DiaryRepository(Mock(), uuid4())
    first, second = uuid4(), uuid4()
    common = {"cutoff": NOW, "retrospective": False, "time_zone": "UTC"}
    repo.real_time_snapshots = Mock(
        return_value=[
            dict(common, entry_id=second, revision=1, data=snapshot(None)),
            dict(common, entry_id=first, revision=3, data=snapshot()),
        ]
    )
    repo.session.execute.return_value.mappings.return_value = []
    rows = baseline_export(repo, [first, second], **STUDY, google_only=False)
    assert [(row.entry_id, row.revision) for row in rows] == [(first, 3), (second, 1)]
    assert rows[0].features.groups()["raw"] == {"sleep_minutes": 420}
    assert rows[1].features.raw.empty
    repo.real_time_snapshots.assert_called_once_with([first, second])


def test_export_rejects_unbound_or_incompatible_inputs_before_reading_history():
    repo = DiaryRepository(Mock(), uuid4())
    key = uuid4()
    row = {
        "entry_id": key,
        "revision": 1,
        "time_zone": "UTC",
        "cutoff": NOW,
        "retrospective": False,
        "data": snapshot(),
    }
    for selection, records, live in [
        ([], [], False),
        ([key, key], [row], False),
        ([key], [], False),
        ([key], [row, row], False),
        ([key], [dict(row, entry_id=uuid4())], False),
        ([key], [dict(row, retrospective=True)], False),
        ([key], [dict(row, cutoff=NOW + timedelta(seconds=1))], False),
        ([key], [dict(row, data=dict(snapshot(), completion_version="diary-completed-v1"))], False),
        ([key], [row], None),
        ([key], [row], True),
        ([key], [dict(row, data=snapshot(GOOGLE_WEARABLES_SOURCE))], False),
    ]:
        repo.real_time_snapshots = Mock(return_value=records)
        with pytest.raises(ValueError):
            baseline_export(repo, selection, **STUDY, google_only=live)
    repo.session.execute.assert_not_called()


def test_database_join_is_owner_scoped_and_excludes_late_revisions(migrated_diary_database):
    factory = _session_factory()
    with factory() as session:
        repo = DiaryRepository(session, uuid4())
        service = DiaryService(repo, VERSION, clock=lambda: NOW + timedelta(minutes=1))
        entry = service.submit(
            CheckIn(
                questionnaire_version="v1",
                client_event_id=uuid4(),
                source="personal",
                time_zone="UTC",
                observed_at=NOW,
                answered_at=NOW + timedelta(seconds=12),
                energy=5,
                note="synthetic private text",
            )
        )
        assert not repo.real_time_snapshots([entry.id])
        reader = WearableRepository(session, repo.owner, google_only=False)
        for day in range(6):
            reader.add(night(str(repo.owner), "synthetic-watch", day))
        data = build_snapshot(reader, subject_id=str(repo.owner), observed_at=NOW)
        assert repo.fulfill(entry.id, VERSION, data)
        yesterday = night(str(repo.owner), "synthetic-watch", 1)
        reader.add(
            yesterday.model_copy(
                update={"revision": 2, "value": 470, "available_at": NOW + timedelta(seconds=1)}
            )
        )
        assert not DiaryRepository(session, uuid4()).real_time_snapshots([entry.id])
        (record,) = repo.real_time_snapshots([entry.id])
        assert set(record) == {
            "entry_id",
            "revision",
            "cutoff",
            "time_zone",
            "retrospective",
            "data",
        }
        (row,) = baseline_export(repo, [entry.id], **STUDY, google_only=False)
        assert row.features.cutoff == NOW
        assert row.features.raw.sleep_minutes == 420
        assert row.features.signals["sleep"].seven.deviation == 60
