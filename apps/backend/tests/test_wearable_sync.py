"""Exercise the production worker against synthetic consent and fake v4 pages only."""

from datetime import UTC, datetime, timedelta
from threading import Event
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
import sqlalchemy as sa
from app import worker
from app.db.models import WearableRevision, WearableSyncState
from app.db.session import _session_factory
from app.repositories.google_health_repository import GoogleHealthRepository
from app.repositories.integration_settings_repository import IntegrationSettingsRepository
from app.repositories.wearable_repository import WearableRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.wearable import WearableQuery
from app.services.encryption_service import EncryptionService
from app.services.google_health_provider import GoogleHealthProvider, TokenGrant
from app.services.google_health_service import GoogleHealthService
from app.services.wearable_status import wearable_status
from app.services.wearable_sync import INTERVAL, WearableSync, next_window
from app.settings import Settings
from cryptography.fernet import Fernet

NOW = datetime(2026, 12, 16, 10, 5, 10, tzinfo=UTC)
MINUTE = NOW.replace(second=0)
OWNER = uuid4()


@pytest.mark.parametrize(
    "signal, days, overlap", [("heart_rate", 1, 6), ("steps", 1, 6), ("sleep", 10, 48)]
)
def test_bounded_sync_windows(signal, days, overlap):
    first = next_window(OWNER, signal, None, NOW)
    assert first.end == MINUTE and first.start == MINUTE - timedelta(days=days)
    state = WearableSyncState(through=first.end, last_attempt_at=NOW)
    assert next_window(OWNER, signal, state, NOW + INTERVAL - timedelta(seconds=1)) is None
    later = next_window(OWNER, signal, state, NOW + timedelta(days=7))
    assert later.start == MINUTE - timedelta(hours=overlap)
    assert later.end == MINUTE + timedelta(days=1)
    assert later.signals == {signal} and later.subject_id == str(OWNER)


@pytest.mark.parametrize(
    "signal, age, expected", [("steps", 2, "stale"), ("sleep", 2, "ok"), ("sleep", 40, "stale")]
)
def test_local_status_only_shows_granted_coverage(signal, age, expected):
    now = datetime.now(UTC)
    repository = Mock(spec=IntegrationSettingsRepository)
    repository.wearable_configuration.return_value = ("diary", False)
    repository.google_health_status.return_value = ("connected", [signal, "heart_rate"], None)
    row = WearableSyncState(
        signal=signal,
        status="ok",
        last_success_at=now,
        latest_reading_at=now - timedelta(hours=age),
    )
    other = "steps" if signal == "sleep" else "sleep"
    repository.sync_states.return_value = {signal: row, other: row}
    result = wearable_status(repository, OWNER, Settings(GOOGLE_HEALTH_SYNC=True), "google_health")
    assert result.status == "partial"
    assert result.sync[signal].status == expected
    assert result.sync[signal].last_success_at == now
    assert result.sync["heart_rate"].status == "pending"
    assert result.sync[other].model_dump(exclude_none=True) == {"status": "denied"}
    repository.sync_states.assert_called_once_with(OWNER)
    repository.google_health_status.return_value = ("disconnected", [], None)
    result = wearable_status(repository, OWNER, Settings(GOOGLE_HEALTH_SYNC=True), "google_health")
    assert all(item.status == "denied" for item in result.sync.values())
    repository.sync_states.assert_called_once()


def test_only_explicit_valid_google_config_starts_sync(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/test")
    monkeypatch.setenv("GOOGLE_HEALTH_CLIENT_ID", "synthetic")
    monkeypatch.setenv("GOOGLE_HEALTH_CLIENT_SECRET", "synthetic")
    monkeypatch.setenv(
        "GOOGLE_HEALTH_REDIRECT_URI", "https://example.org/google-health/oauth/callback"
    )
    monkeypatch.setenv("APP_SECRET_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GOOGLE_HEALTH_TIME_ZONE", "UTC")
    monkeypatch.setenv("WEARABLE_MODE", "google_health")
    monkeypatch.delenv("GOOGLE_HEALTH_SYNC", raising=False)
    start = Mock()
    monkeypatch.setattr(worker, "run_worker", start)
    monkeypatch.setattr(worker, "build_session_factory", Mock())
    assert worker.main() == 0
    assert start.call_args.kwargs["sync"] is None
    monkeypatch.setenv("GOOGLE_HEALTH_SYNC", "true")
    assert worker.main() == 0
    assert isinstance(start.call_args.kwargs["sync"], WearableSync)
    monkeypatch.setenv("GOOGLE_HEALTH_TIME_ZONE", "invalid/zone")
    assert worker.main() == 0
    assert start.call_args.kwargs["sync"] is None
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    monkeypatch.setenv("GOOGLE_HEALTH_TIME_ZONE", "UTC")
    assert worker.main() == 0
    assert start.call_args.kwargs["sync"] is None


def test_sync_failure_and_stop_never_disclose_exceptions_or_stop_diary(caplog):
    sync = WearableSync(Mock(), OWNER, Mock(), Mock(), time_zone="UTC")
    sync._sync = Mock(side_effect=[RuntimeError("private-value"), None, None])
    stop = Event()
    sync.run_once(stop)
    assert sync._sync.call_count == 3
    assert "private-value" not in caplog.text
    stop.set()
    sync.run_once(stop)
    assert sync._sync.call_count == 3


@pytest.fixture
def connected(migrated_diary_database, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("Unexpected live request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    factory = _session_factory()
    provider = Mock(spec=GoogleHealthProvider)
    provider.authorization_url.side_effect = lambda state, verifier: state
    provider.exchange.return_value = TokenGrant(
        "synthetic", "refresh", 3600, frozenset({"steps", "sleep"})
    )
    encryption = EncryptionService(encryption_key=Fernet.generate_key().decode())
    now = Mock(return_value=NOW)
    with factory() as session:
        auth = GoogleHealthService(
            GoogleHealthRepository(session, OWNER),
            provider,
            encryption,
            mode="google_health",
            clock=now,
        )
        assert auth.finish(auth.start(), "code", None) == "partial"
        handler = Mock()
        sync = WearableSync(
            factory,
            OWNER,
            provider,
            encryption,
            time_zone="UTC",
            clock=now,
            transport=httpx.MockTransport(handler),
        )
        yield factory, sync, auth, handler, now


def steps(value: int) -> dict:
    return {
        "steps": {
            "interval": {"startTime": "2026-12-16T10:00:00Z", "endTime": "2026-12-16T10:01:00Z"},
            "count": str(value),
        }
    }


def test_scheduled_sync_persists_with_idle_diary_and_replays_safely(connected, monkeypatch):
    factory, sync, auth, handler, now = connected
    count = 8
    fail_page = False

    def respond(request):
        assert request.headers["Authorization"] == "Bearer synthetic"
        assert "heart-rate" not in request.url.path
        if "/sleep/" in request.url.path:
            return httpx.Response(200, json={})
        assert "/steps/" in request.url.path
        if "pageToken" not in request.url.params:
            return httpx.Response(200, json={"dataPoints": [steps(count)], "nextPageToken": "p"})
        if fail_page:
            return httpx.Response(429, headers={"Retry-After": "90"})
        return httpx.Response(200, json={"dataPoints": [steps(count)]})

    handler.side_effect = respond
    done = Event()
    run = sync.run_once

    def observe(stop):
        run(stop)
        done.set()

    def idle(runtime):
        assert runtime.run_once() == 0
        assert done.wait(15)

    monkeypatch.setattr(sync, "run_once", observe)
    monkeypatch.setattr(worker, "WorkerHealthServer", Mock())
    monkeypatch.setattr(worker.signal, "signal", Mock())
    monkeypatch.setattr(worker.WorkerRuntime, "run_forever", idle)
    worker.run_worker(session_factory=factory, sync=sync)
    stop = Event()
    run(stop)
    assert handler.call_count == 3
    with factory() as session:
        store = WearableSyncRepository(session, OWNER)
        assert store.get("steps").through == MINUTE
        assert store.get("heart_rate") is None
        assert store.get("sleep").status == "absent"
        assert WearableSyncRepository(session, uuid4()).get("steps") is None
        # Another worker cannot overlap a held import lock.
        assert store.try_lock()
        now.return_value = NOW + INTERVAL
        run(stop)
        assert handler.call_count == 3

    run(stop)
    assert handler.call_count == 6
    count = 11
    fail_page = True
    now.return_value = NOW + INTERVAL * 2
    run(stop)
    with factory() as session:
        state = WearableSyncRepository(session, OWNER).get("steps")
        assert state.status == "error" and state.through == MINUTE + INTERVAL
        assert session.scalar(sa.select(sa.func.count()).select_from(WearableRevision)) == 1

    fail_page = False
    now.return_value = NOW + INTERVAL * 3
    run(stop)
    with factory() as session:
        query = WearableQuery(
            subject_id=str(OWNER),
            signals={"steps"},
            start=MINUTE - timedelta(minutes=6),
            end=MINUTE,
            as_of=NOW,
        )
        repository = WearableRepository(session, OWNER)
        assert repository.read(query.model_copy(update={"as_of": MINUTE})) == ()
        (old,) = repository.read(query)
        (new,) = repository.read(query.model_copy(update={"as_of": now()}))
        assert (old.value, old.revision, old.available_at) == (8, 1, NOW)
        assert (new.value, new.revision, new.available_at) == (11, 2, now())
    auth.unlink()
    handler.reset_mock()
    now.return_value += INTERVAL
    run(stop)
    handler.assert_not_called()


def test_replacement_grant_during_save_discards_pending_batch(connected, monkeypatch):
    factory, sync, auth, handler, now = connected
    handler.return_value = httpx.Response(200, json={"dataPoints": [steps(1)]})
    save = WearableSyncRepository.save

    def replace_grant(store, *args, **kwargs):
        save(store, *args, **kwargs)
        auth.unlink()
        assert auth.finish(auth.start(), "replacement", None) == "partial"

    monkeypatch.setattr(WearableSyncRepository, "save", replace_grant)
    sync._sync("steps", Event())
    with factory() as session:
        assert WearableSyncRepository(session, OWNER).get("steps") is None
        assert session.scalar(sa.select(WearableRevision)) is None
