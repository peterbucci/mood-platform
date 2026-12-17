"""Synthetic consent, refresh and revocation. No real provider or watch is involved."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from queue import Queue
from threading import Barrier, Event
from time import monotonic
from unittest.mock import Mock, call
from uuid import UUID, uuid4

import httpx
import pytest
from app.db.models import GoogleHealthConnection
from app.db.session import _session_factory
from app.repositories.google_health_repository import GoogleHealthRepository
from app.services.encryption_service import EncryptionService
from app.services.google_health_provider import GoogleHealthProvider, ProviderError, TokenGrant
from app.services.google_health_service import GoogleHealthDisabled, GoogleHealthService
from cryptography.fernet import Fernet
from sqlalchemy import text

PAST = datetime(2000, 1, 1, tzinfo=UTC)
GRANT = TokenGrant("first", "renew", 3600, frozenset({"steps", "sleep"}), 7 * 86400)


@pytest.fixture
def provider() -> Mock:
    google = Mock(spec=GoogleHealthProvider)
    google.authorization_url.side_effect = lambda state, verifier: state
    google.exchange.return_value = GRANT
    google.refresh.return_value = TokenGrant("second", None, 3600, None)
    return google


@pytest.fixture
def encryption() -> EncryptionService:
    return EncryptionService(encryption_key=Fernet.generate_key().decode())


@pytest.fixture
def connected(provider, encryption):
    repository = Mock(spec=GoogleHealthRepository)
    repository.owner = uuid4()
    repository.is_demo.return_value = False
    row = GoogleHealthConnection(user_id=repository.owner, status="disconnected", granted=[])
    repository.locked.side_effect = lambda **kwargs: nullcontext(row)
    service = GoogleHealthService(repository, provider, encryption, mode="google_health")
    assert service.finish(service.start(), "code", None) == "partial"
    return service, row, repository


def test_pending_consent_expires_at_ten_minutes_even_after_restart(connected, provider, encryption):
    service, row, repository = connected
    state = service.start()
    expires = row.state_expires_at
    restarted = GoogleHealthService(
        repository, provider, encryption, mode="google_health", clock=lambda: expires
    )
    assert restarted.finish(state, "late", None) == "invalid"
    assert row.state_digest is row.verifier_encrypted is row.state_expires_at is None
    assert row.status == "connected"
    assert provider.exchange.call_count == 1


def test_partial_grant_retries_401_once_and_preserves_refresh_lifetime(connected, provider):
    service, row, _ = connected
    previous = row.refresh_encrypted, row.refresh_expires_at
    assert datetime.now(UTC) + timedelta(days=6) < row.refresh_expires_at
    read = Mock(side_effect=[httpx.Response(401), httpx.Response(200)])
    assert service.run_read("heart_rate", read) is None
    assert service.run_read("steps", read).status_code == 200
    assert read.call_args_list == [call("first"), call("second")]
    assert (row.refresh_encrypted, row.refresh_expires_at) == previous
    assert row.granted == ["steps", "sleep"]
    provider.refresh.assert_called_once_with("renew")


@pytest.mark.parametrize("expired", [False, True])
def test_cancellation_while_waiting_for_grant_lock_skips_provider(connected, provider, expired):
    service, row, repo = connected
    if expired:
        row.expires_at = PAST
    stop = Event()

    def acquire():
        stop.set()
        return nullcontext(row)

    repo.locked.side_effect = acquire
    assert service.run_read("steps", pytest.fail, cancelled=stop.is_set) is None
    provider.refresh.assert_not_called()
    assert row.status == "connected"


@pytest.mark.parametrize("reason", ["invalid_grant", "second_401", "expired", "corrupt"])
def test_unusable_grant_requires_reconnect_across_restarts(connected, provider, encryption, reason):
    service, row, repository = connected
    read = Mock(return_value=httpx.Response(401))
    if reason == "invalid_grant":
        provider.refresh.side_effect = ProviderError(permanent=True)
    elif reason == "expired":
        row.refresh_expires_at = PAST
    elif reason == "corrupt":
        row.access_encrypted = row.refresh_encrypted
    assert service.run_read("steps", read) is None
    assert row.status == "reconnect_required" and not row.granted
    assert row.access_encrypted is row.refresh_encrypted is row.expires_at is None
    restarted = GoogleHealthService(repository, provider, encryption, mode="google_health")
    assert restarted.run_read("steps", read) is None
    assert read.call_count == {"invalid_grant": 1, "second_401": 2}.get(reason, 0)
    assert provider.refresh.call_count == int(reason in {"invalid_grant", "second_401"})
    assert restarted.finish(restarted.start(), "replacement", None) == "partial"


def test_refresh_can_reduce_permissions_and_never_adds_new_ones(connected, provider):
    service, row, _ = connected
    row.expires_at = PAST
    read = Mock(return_value=httpx.Response(200))
    provider.refresh.return_value = TokenGrant(
        "new", "rotated", 3600, frozenset({"heart_rate", "steps"})
    )
    assert service.run_read("sleep", read) is None
    assert row.granted == ["steps"]
    assert service.run_read("heart_rate", read) is None
    assert service.run_read("steps", read).status_code == 200
    read.assert_called_once_with("new")
    row.expires_at = PAST
    provider.refresh.return_value = TokenGrant("unused", None, 3600, frozenset())
    assert service.run_read("steps", read) is None
    assert provider.refresh.call_args_list == [call("renew"), call("rotated")]
    assert row.status == "denied" and row.refresh_encrypted is None
    assert read.call_count == 1


def test_transient_failures_preserve_latest_credentials(connected, provider):
    service, row, _ = connected
    row.expires_at = PAST
    provider.refresh.side_effect = ProviderError()
    read = Mock(side_effect=httpx.ReadTimeout("synthetic-private"))
    with pytest.raises(ProviderError):
        service.run_read("sleep", read)
    read.assert_not_called()
    assert row.status == "connected"
    provider.refresh.side_effect = None
    provider.refresh.return_value = TokenGrant("next", "replacement", 3600, None)
    with pytest.raises(ProviderError) as failure:
        service.run_read("sleep", read)
    assert failure.value.__context__ is None
    read.assert_called_once_with("next")
    assert service.unlink() == "confirmed"
    provider.revoke.assert_called_once_with("replacement")


def test_reauthorization_never_combines_accounts_or_drops_an_existing_grant(connected, provider):
    service, row, _ = connected
    saved = row.access_encrypted, row.refresh_encrypted
    provider.exchange.return_value = TokenGrant("other-account", None, 3600, frozenset({"steps"}))
    state = service.start()
    assert service.finish(state, "new", None) == "failed"
    assert service.finish(state, "new", None) == "invalid"
    assert service.finish(service.start(), None, "access_denied") == "denied"
    assert row.status == "connected" and (row.access_encrypted, row.refresh_encrypted) == saved
    provider.revoke.assert_not_called()


def test_unlink_cancels_pending_consent_even_when_remote_revocation_fails(connected, provider):
    service, row, _ = connected
    provider.revoke.side_effect = ProviderError()
    state = service.start()
    assert service.unlink() == "unconfirmed"
    assert service.finish(state, "late", None) == "invalid"
    assert service.run_read("sleep", pytest.fail) is None
    assert row.status == "disconnected"
    assert row.access_encrypted is row.refresh_encrypted is row.verifier_encrypted is None
    provider.refresh.assert_not_called()
    assert provider.exchange.call_count == 1


@pytest.mark.parametrize("mode", ["diary", "demo", "invalid_settings"])
def test_worker_requires_validated_google_mode(connected, provider, encryption, mode):
    _, _, repository = connected
    service = GoogleHealthService(repository, provider, encryption, mode=mode)
    provider.reset_mock()
    with pytest.raises(GoogleHealthDisabled):
        service.run_read("steps", pytest.fail)
    assert not provider.mock_calls


def test_actual_demo_database_blocks_every_provider_operation(connected, provider):
    service, _, repository = connected
    state = service.start()
    provider.reset_mock()
    repository.is_demo.return_value = True
    for action in (
        service.start,
        service.unlink,
        lambda: service.finish(state, "code", None),
        lambda: service.run_read("steps", pytest.fail),
    ):
        with pytest.raises(GoogleHealthDisabled):
            action()
    assert not provider.mock_calls


@pytest.fixture
def expired_owner(migrated_diary_database, provider, encryption) -> UUID:
    owner = uuid4()
    with _session_factory()() as session:
        repo = GoogleHealthRepository(session, owner)
        service = GoogleHealthService(repo, provider, encryption, mode="google_health")
        assert service.finish(service.start(), "code", None) == "partial"
        with repo.locked() as row:
            row.expires_at = PAST
    return owner


@pytest.mark.parametrize("challenge", [False, True])
def test_cancel_during_refresh_commits_rotation_without_another_request(
    expired_owner, provider, encryption, challenge
):
    factory = _session_factory()
    stop = Event()

    def rotate(token):
        stop.set()
        return TokenGrant("new", "rotated", 3600, None)

    provider.refresh.side_effect = rotate
    read = Mock(return_value=httpx.Response(401))
    with factory() as session:
        repo = GoogleHealthRepository(session, expired_owner)
        if challenge:
            with repo.locked() as row:
                row.expires_at = datetime.now(UTC) + timedelta(hours=1)
        service = GoogleHealthService(repo, provider, encryption, mode="google_health")
        assert service.run_read("steps", read, cancelled=stop.is_set) is None
        assert read.call_count == int(challenge)

    with factory() as session:
        repo = GoogleHealthRepository(session, expired_owner)
        restarted = GoogleHealthService(repo, provider, encryption, mode="google_health")
        resumed = Mock(return_value=httpx.Response(200))
        assert restarted.run_read("steps", resumed).status_code == 200
        resumed.assert_called_once_with("new")
        assert restarted.unlink() == "confirmed"
    provider.refresh.assert_called_once_with("renew")
    provider.revoke.assert_called_once_with("rotated")


def test_separate_workers_refresh_only_once_and_observe_revocation(
    expired_owner, provider, encryption
):
    owner = expired_owner
    factory = _session_factory()
    # Force both sessions to cache the expired row before either takes the lock.
    ready = Barrier(2, timeout=10)

    def worker():
        with factory() as session:
            repo = GoogleHealthRepository(session, owner)
            service = GoogleHealthService(repo, provider, encryption, mode="google_health")
            stale = repo.get()
            assert stale.expires_at == PAST
            ready.wait()
            return service.run_read("steps", lambda token: httpx.Response(200, text=token)).text

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(worker) for _ in range(2)]
        assert [job.result(timeout=15) for job in jobs] == ["second", "second"]
    provider.refresh.assert_called_once_with("renew")

    with factory() as session:
        repo = GoogleHealthRepository(session, owner)
        service = GoogleHealthService(repo, provider, encryption, mode="google_health")
        provider.refresh.side_effect = ProviderError(permanent=True)
        assert service.run_read("steps", lambda _: httpx.Response(401)) is None
    with factory() as session:
        repo = GoogleHealthRepository(session, owner)
        assert repo.get().status == "reconnect_required"
        service = GoogleHealthService(repo, provider, encryption, mode="google_health")
        assert service.run_read("steps", pytest.fail) is None
    assert provider.refresh.call_count == 2


def test_unlink_during_refresh_revokes_rotated_grant_and_stops_reads(
    expired_owner: UUID, provider: Mock, encryption: EncryptionService
) -> None:
    factory = _session_factory()
    unlink_pid: Queue[int] = Queue()
    refreshing = Event()

    def disconnect() -> str:
        with factory() as session:
            repo = GoogleHealthRepository(session, expired_owner)
            service = GoogleHealthService(repo, provider, encryption, mode="google_health")
            # Keep the pre-rotation row in this session's identity map.
            cached = repo.get()
            assert cached.expires_at == PAST
            unlink_pid.put(session.scalar(text("SELECT pg_backend_pid()")))
            assert refreshing.wait(timeout=10)
            return service.unlink()

    with factory() as session, ThreadPoolExecutor(max_workers=1) as pool:
        repo = GoogleHealthRepository(session, expired_owner)
        service = GoogleHealthService(repo, provider, encryption, mode="google_health")
        cached = repo.get()
        pending = pool.submit(disconnect)
        pid = unlink_pid.get(timeout=10)

        def rotate(token: str) -> TokenGrant:
            refreshing.set()
            # Release the new grant only once PostgreSQL confirms unlink is queued
            # behind this transaction. A thread starting alone cannot prove overlap.
            blocked = text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))")
            deadline = monotonic() + 10
            while not session.scalar(blocked, {"pid": pid}):
                if monotonic() >= deadline:
                    pytest.fail("Unlink never waited for the in-flight refresh")
            return TokenGrant("new", "rotated", 3600, None)

        provider.refresh.side_effect = rotate
        provider.revoke.return_value = True
        read = Mock(return_value=httpx.Response(200))
        assert service.run_read("steps", read).status_code == 200
        assert pending.result(timeout=10) == "confirmed"
        assert cached.status == "connected"
        assert service.run_read("steps", read) is None
        assert cached.status == "disconnected"
        assert cached.access_encrypted is cached.refresh_encrypted is None

    with factory() as session:
        repo = GoogleHealthRepository(session, expired_owner)
        restarted = GoogleHealthService(repo, provider, encryption, mode="google_health")
        assert restarted.run_read("sleep", read) is None
    read.assert_called_once_with("new")
    provider.refresh.assert_called_once_with("renew")
    provider.revoke.assert_called_once_with("rotated")
