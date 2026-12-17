"""End-to-end follow-up with a synthetic diary and a disposable PostgreSQL database."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from app import worker
from app.db.models import GoogleHealthConnection, MoodCompletion, MoodSnapshot, User
from app.db.session import _session_factory
from app.repositories.completion_repository import CompletionRepository
from app.repositories.diary_repository import DiaryRepository
from app.repositories.wearable_repository import WearableRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.diary import CheckIn, Correction
from app.schemas.predictors import COMPLETION_VERSION, VERSION
from app.schemas.wearable import GOOGLE_WEARABLES_SOURCE, WearableReading
from app.services import snapshot_completion
from app.services.diary_service import DiaryConflict, DiaryService
from app.services.features.snapshot import predictors_for_entry
from app.services.snapshot_completion import finalize_due_once
from app.worker import process_pending_once, stored_window_extractor

START = datetime(2026, 1, 15, 10, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
DEADLINE = START + timedelta(hours=24)


@pytest.fixture
def diary(migrated_diary_database, monkeypatch):
    owner = uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    return _session_factory(), owner


def check_in(source="personal"):
    return CheckIn(
        questionnaire_version="v1",
        time_zone="UTC",
        source=source,
        observed_at=START,
        answered_at=START + MINUTE,
        client_event_id=uuid4(),
        energy=5,
    )


def pulse(owner: UUID, minute: int, at: datetime, value: float, *, revision=1, live=False):
    return WearableReading(
        subject_id=str(owner),
        source=GOOGLE_WEARABLES_SOURCE if live else "synthetic",
        record_id=f"pulse-{minute}",
        signal="heart_rate",
        revision=revision,
        time_zone="UTC",
        start_at=START + minute * MINUTE,
        available_at=at,
        value=value,
        unit="bpm",
    )


def run_original(factory):
    return process_pending_once(
        session_factory=factory, diary_extractor=stored_window_extractor(factory, version=VERSION)
    )


def test_active_worker_finalizes_when_no_new_diary_jobs_arrive(monkeypatch):
    owner, factory = uuid4(), Mock()
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setattr(worker, "WorkerHealthServer", Mock())
    monkeypatch.setattr(worker.signal, "signal", Mock())
    monkeypatch.setattr(worker, "process_pending_once", Mock(return_value=0))
    finalize = Mock(return_value=1)
    monkeypatch.setattr(worker, "finalize_due_once", finalize)
    monkeypatch.setattr(worker.WorkerRuntime, "run_forever", lambda runtime: runtime.run_once())
    worker.run_worker(session_factory=factory, diary_extractor=None)
    finalize.assert_not_called()
    worker.run_worker(
        session_factory=factory,
        diary_extractor=stored_window_extractor(factory, version=VERSION),
        request_batch_size=3,
    )
    finalize.assert_called_once_with(factory, owner, limit=3)


def test_delayed_upload_edits_and_restarts_preserve_original_and_seal_once(diary):
    factory, owner = diary
    upload = DEADLINE + timedelta(hours=3)
    event = check_in()
    with factory() as session:
        service = DiaryService(DiaryRepository(session, owner), VERSION, clock=lambda: upload)
        entry = service.submit(event)
        recall = service.submit(check_in("retrospective"))
        assert service.submit(event).id == entry.id
        assert not CompletionRepository(session, owner).intent(recall.id)

    with factory.begin() as session:
        store = WearableRepository(session, owner)
        # Same instant, 23 on-time minutes, one late minute, then a correction
        # exactly at the deadline. Another correction arrives after the deadline.
        for minute in range(-25, -2):
            store.add(pulse(owner, minute, START, 60))
        delayed = pulse(owner, -2, START + 4 * MINUTE, 72)
        store.add(delayed)
        store.add(delayed.model_copy(update={"available_at": upload}))
        store.add(pulse(owner, -2, DEADLINE, 84, revision=2))
        store.add(pulse(owner, -2, DEADLINE + MINUTE, 120, revision=3))
        store.add(pulse(owner, 1, START + 4 * MINUTE, 110))
    assert finalize_due_once(factory, owner, clock=lambda: upload) == 0
    with factory.begin() as session:
        assert WearableSyncRepository(session, owner).try_lock()
        assert run_original(factory) == 0
    assert run_original(factory) == 2
    with factory() as session:
        repo = DiaryRepository(session, owner)
        original = session.get(MoodSnapshot, (entry.id, VERSION))
        frozen = original.data, original.fulfilled_at
        assert frozen[0]["signals"]["heart_rate"]["observed_minutes"] == 23
        assert predictors_for_entry(repo, entry.id).empty
        assert CompletionRepository(session, owner).due_ids(upload, 10) == [entry.id]

    # A competing import is still writing revisions. Do not finalize midway.
    with factory.begin() as session:
        assert WearableSyncRepository(session, owner).try_lock()
        assert finalize_due_once(factory, owner, clock=lambda: upload) == 0
    # Another worker holding the intent, or a worker crash, cannot produce two results.
    with factory.begin() as session:
        assert CompletionRepository(session, owner).claim(entry.id, upload)
        assert finalize_due_once(factory, owner, clock=lambda: upload) == 0
    assert finalize_due_once(factory, uuid4(), clock=lambda: upload) == 0
    assert finalize_due_once(factory, owner, clock=lambda: upload) == 1
    with factory() as session:
        service = DiaryService(
            DiaryRepository(session, owner), VERSION, clock=lambda: upload + MINUTE
        )
        service.correct(entry.id, Correction(expected_revision=1, energy=2))
        assert service.submit(event).revision == 2
    assert run_original(factory) == 0
    assert finalize_due_once(factory, owner, clock=lambda: upload + MINUTE) == 0
    with factory() as session:
        repo = DiaryRepository(session, owner)
        row = session.get(MoodSnapshot, (entry.id, VERSION))
        assert (row.data, row.fulfilled_at) == frozen
        assert predictors_for_entry(repo, entry.id).empty
        service = DiaryService(repo, VERSION)
        pair = service.export_snapshots([entry.id]).rows[0]
        assert pair.real_time.predictors.empty and pair.revision == 2
        assert pair.completed.predictors.mean_heart_rate_bpm == 61
        assert pair.completed.availability_cutoff == DEADLINE
        assert pair.completed.finalized_at == upload
        info = pair.completed.signals.heart_rate
        assert (info.observed_minutes, info.latest_at, info.available_at) == (
            24,
            START - 2 * MINUTE,
            DEADLINE,
        )
        assert service.snapshots(recall.id).completed.status == "unavailable"
        assert not repo.manifest_current({entry.id: 1})
    with factory() as session:
        service = DiaryService(DiaryRepository(session, owner), VERSION)
        service.delete(entry.id)
        with pytest.raises(DiaryConflict):
            service.submit(event)
    with factory() as session:
        assert session.get(MoodCompletion, (entry.id, VERSION, COMPLETION_VERSION)) is None
        assert not DiaryRepository(session, owner).manifest_current({entry.id: 2})


def test_failure_rollback_and_deletion_after_scan_cannot_restore_an_entry(
    diary, monkeypatch, caplog
):
    factory, owner = diary
    with factory() as session:
        entry = DiaryService(DiaryRepository(session, owner), VERSION).submit(check_in())
    assert run_original(factory) == 1
    assert finalize_due_once(factory, owner, clock=lambda: DEADLINE - MINUTE) == 0

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic-private")

    with monkeypatch.context() as patch:
        patch.setattr(snapshot_completion, "build_completed_snapshot", fail)
        assert finalize_due_once(factory, owner, clock=lambda: DEADLINE) == 0
        assert "synthetic-private" not in caplog.text
    with factory() as session:
        assert CompletionRepository(session, owner).due_ids(DEADLINE, 1) == [entry.id]
    with factory() as session:
        DiaryService(DiaryRepository(session, owner), VERSION).delete(entry.id)
    with factory.begin() as session:
        assert CompletionRepository(session, owner).claim(entry.id, DEADLINE) is None
    assert finalize_due_once(factory, owner, clock=lambda: DEADLINE) == 0


@pytest.mark.parametrize("change", ["none", "new_grant", "disconnected", "missing", "local"])
def test_authorization_is_bounded_by_the_saved_and_current_grants(diary, change):
    factory, owner = diary
    with factory.begin() as session:
        session.add(User(id=owner))
        session.flush()
        if change != "missing":
            session.add(
                GoogleHealthConnection(
                    user_id=owner,
                    grant_id=uuid4(),
                    status="connected",
                    granted=["heart_rate"],
                    access_encrypted="synthetic",
                    refresh_encrypted="synthetic",
                    expires_at=DEADLINE,
                )
            )
        repo = WearableRepository(session, owner)
        repo.add(pulse(owner, -2, START, 75, live=True))
        repo.add(pulse(owner, -1, START, 100))  # A fixture must not fill a live gap.
        repo.add(pulse(owner, -3, START + MINUTE, 85, live=True))
    with factory() as session:
        entry = DiaryService(
            DiaryRepository(session, owner, require_grant=change != "local"),
            VERSION,
            clock=lambda: START + MINUTE,
        ).submit(check_in())
    assert run_original(factory) == 1
    with factory.begin() as session:
        grant = session.get(GoogleHealthConnection, owner)
        if change == "new_grant":
            grant.grant_id = uuid4()
        elif change == "disconnected":
            grant.grant_id = grant.access_encrypted = grant.refresh_encrypted = None
            grant.status, grant.granted, grant.expires_at = "disconnected", [], None
        elif change == "none":
            grant.granted = ["heart_rate", "steps"]
    assert finalize_due_once(factory, owner, clock=lambda: DEADLINE) == 1
    with factory() as session:
        views = DiaryService(DiaryRepository(session, owner), VERSION).snapshots(entry.id)
        if change == "local":
            for view in (views.real_time, views.completed):
                assert view.signals.heart_rate.value == 100
                assert view.signals.heart_rate.source == "wearable"
            return
        for view in (views.real_time, views.completed):
            assert (
                view.signals.steps.missing_reason == view.signals.sleep.missing_reason == "denied"
            )
        assert views.real_time.signals.heart_rate.value == (None if change == "missing" else 75)
        if change == "none":
            assert views.completed.signals.heart_rate.source == "google_health"
            assert views.completed.signals.heart_rate.value == 80
        else:
            assert views.completed.signals.heart_rate.missing_reason == "denied"
