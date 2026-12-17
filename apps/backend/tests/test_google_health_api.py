"""Browser OAuth against an isolated diary database. No Google account or network required."""

import base64
import hashlib
import logging
import os
import secrets
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from app.db.models import GoogleHealthConnection
from app.db.session import _session_factory, get_db_session
from app.dependencies import get_google_health_provider
from app.main import app
from app.repositories.google_health_repository import GoogleHealthRepository
from app.services.encryption_service import EncryptionService
from app.services.google_health_provider import GoogleHealthProvider, ProviderError, TokenGrant
from app.services.google_health_service import GoogleHealthService
from app.services.mood_entry_service import get_owner_user_id
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from owner_client import owner_client

START = "/google-health/oauth/start"
CALLBACK = "/google-health/oauth/callback"
UNLINK = "/google-health/oauth/unlink"
STATUS = "/wearables/status"
SECRET = "synthetic-client-secret"
CODE = "synthetic-code"
ACCESS = "synthetic-access"
REFRESH = "synthetic-refresh"
NEW_ACCESS = "rotated-access"
NEW_REFRESH = "rotated-refresh"
PRIVATE_DETAIL = "synthetic-provider-diagnostic"
SIGNALS = frozenset({"steps", "heart_rate", "sleep"})


@pytest.fixture
def google_config(monkeypatch: pytest.MonkeyPatch) -> GoogleHealthProvider:
    def no_network(*args, **kwargs):
        pytest.fail("Unexpected outbound request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    client_id = "synthetic.apps.googleusercontent.com"
    redirect = f"https://diary.example.org{CALLBACK}"
    monkeypatch.setenv("OWNER_USER_ID", str(uuid4()))
    monkeypatch.setenv("WEARABLE_MODE", "google_health")
    monkeypatch.setenv("APP_SECRET_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GOOGLE_HEALTH_CLIENT_ID", client_id)
    monkeypatch.setenv("GOOGLE_HEALTH_CLIENT_SECRET", SECRET)
    monkeypatch.setenv("GOOGLE_HEALTH_REDIRECT_URI", redirect)
    for name in list(os.environ):
        if name.startswith("FITBIT_"):
            monkeypatch.delenv(name)
    return GoogleHealthProvider(client_id, SECRET, redirect)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch, google_config: GoogleHealthProvider) -> Mock:
    fake = Mock(spec=GoogleHealthProvider)
    fake.authorization_url.side_effect = google_config.authorization_url
    fake.exchange.return_value = TokenGrant(ACCESS, REFRESH, 3600, SIGNALS)
    monkeypatch.setitem(app.dependency_overrides, get_google_health_provider, lambda: fake)
    return fake


@pytest.fixture
def clients(
    migrated_diary_database: str, provider: Mock
) -> Iterator[tuple[TestClient, TestClient]]:
    with owner_client(app) as owner, TestClient(app) as browser:
        yield owner, browser


def _authorization(owner: TestClient) -> dict[str, list[str]]:
    response = owner.post(START)
    assert response.status_code == 200
    assert response.json().keys() == {"authorization_url"}
    assert SECRET not in response.text and os.environ["OWNER_API_KEY"] not in response.text
    url = urlsplit(response.json()["authorization_url"])
    assert (url.scheme, url.netloc) == ("https", "accounts.google.com")
    return parse_qs(url.query)


def _start(owner: TestClient) -> str:
    return _authorization(owner)["state"][0]


def _callback(browser: TestClient, state: str) -> httpx.Response:
    return browser.get(CALLBACK, params={"state": state, "code": CODE})


def _check_status(owner: TestClient, status: str, granted: frozenset[str] = frozenset()) -> None:
    result = owner.get(STATUS).json()
    assert sorted(result.pop("granted")) == sorted(granted)
    assert result == {"google_health": True, "status": status}


def _connection() -> GoogleHealthConnection:
    with _session_factory()() as session:
        row = session.get(GoogleHealthConnection, get_owner_user_id())
        assert row is not None
        return row


def _save_entry(owner: TestClient) -> dict:
    saved = owner.post(
        "/diary",
        json={
            "client_event_id": str(uuid4()),
            "observed_at": "2026-07-07T14:00:00Z",
            "answered_at": "2026-07-07T14:00:09Z",
            "time_zone": "UTC",
            "source": "personal",
            "questionnaire_version": "v1",
            "energy": 5,
        },
    )
    assert saved.status_code == 201
    return saved.json()


@pytest.mark.parametrize(
    ("granted", "status", "revoked"),
    [(SIGNALS, "connected", True), (frozenset({"steps"}), "partial", False)],
)
def test_consent_and_disconnect(clients, provider, caplog, granted, status, revoked):
    owner, browser = clients
    caplog.set_level(logging.INFO, logger="app")
    provider.exchange.return_value = TokenGrant(ACCESS, REFRESH, 3600, granted)
    provider.revoke.return_value = revoked
    _check_status(owner, "disconnected")
    state = _start(owner)
    pending = _connection()
    assert pending.state_digest and state not in pending.state_digest
    verifier = provider.authorization_url.call_args.args[1]
    cipher = Fernet(os.environ["APP_SECRET_ENCRYPTION_KEY"].encode())
    assert cipher.decrypt(pending.verifier_encrypted.encode()).decode().endswith(verifier)

    response = _callback(browser, state)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert _callback(browser, state).status_code == 400
    provider.exchange.assert_called_once_with(CODE, verifier)
    row = _connection()
    assert row.state_digest is row.verifier_encrypted is row.state_expires_at is None
    assert cipher.decrypt(row.access_encrypted.encode()).decode().endswith(ACCESS)
    assert cipher.decrypt(row.refresh_encrypted.encode()).decode().endswith(REFRESH)
    _check_status(owner, status, granted)
    provider.refresh.assert_not_called()

    saved = _save_entry(owner)
    pending_state = _start(owner)
    unlink = owner.post(UNLINK)
    assert unlink.status_code == 200
    assert unlink.json() == {"revocation": "confirmed" if revoked else "unconfirmed"}
    assert _callback(browser, pending_state).status_code == 400
    provider.exchange.assert_called_once()
    assert owner.post(UNLINK).json() == {"revocation": "not_needed"}
    provider.revoke.assert_called_once_with(REFRESH)
    _check_status(owner, "disconnected")
    assert owner.get("/diary").json() == [saved]
    with _session_factory()() as session:
        row = session.get(GoogleHealthConnection, get_owner_user_id())
        assert row is None or row.access_encrypted is row.refresh_encrypted is None
    # httpx logs the test browser's own URL. Inspect the server's output separately.
    logs = [r.getMessage() for r in caplog.records if r.name.startswith(("app", "uvicorn"))]
    output = response.text + str(response.headers) + "".join(logs)
    for value in (CODE, SECRET, ACCESS, REFRESH, state, verifier, pending_state):
        assert value not in output


def test_callback_rejects_bad_state_and_consumes_denial(clients, provider, monkeypatch):
    owner, browser = clients
    previous = _start(owner)
    state = _start(owner)
    assert _callback(browser, previous).status_code == 400
    with monkeypatch.context() as other_owner:
        other_owner.setenv("OWNER_USER_ID", str(uuid4()))
        assert _callback(browser, state).status_code == 400
    for params in (
        {"code": CODE},
        {"state": secrets.token_urlsafe(32), "code": CODE},
        {"state": state},
        {"state": [state, state], "code": CODE},
        {"state": state, "code": [CODE, CODE]},
        {"state": state, "code": CODE, "error": "access_denied"},
    ):
        assert browser.get(CALLBACK, params=params).status_code == 400
    denial = browser.get(
        CALLBACK,
        params={"state": state, "error": "access_denied", "error_description": "synthetic-detail"},
    )
    assert denial.status_code == 400
    assert state not in denial.text and "synthetic-detail" not in denial.text
    assert _callback(browser, state).status_code == 400
    _check_status(owner, "denied")
    provider.exchange.assert_not_called()


def test_expired_state_cannot_authorize(clients, provider):
    owner, browser = clients
    state = _start(owner)
    with _session_factory()() as session:
        row = session.get(GoogleHealthConnection, get_owner_user_id())
        row.state_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
        session.commit()
    assert _callback(browser, state).status_code == 400
    provider.exchange.assert_not_called()


def test_expired_refresh_token_requires_reconnect_without_provider_io(clients, provider):
    owner, browser = clients
    assert _callback(browser, _start(owner)).status_code == 200
    with _session_factory()() as session:
        row = session.get(GoogleHealthConnection, get_owner_user_id())
        row.refresh_expires_at = datetime(2000, 1, 1, tzinfo=UTC)
        session.commit()
    provider.reset_mock()
    with owner_client(app) as restarted:
        _check_status(restarted, "reconnect_required")
    assert provider.mock_calls == []


def test_failed_reauthorization_preserves_existing_grant(clients, provider):
    owner, browser = clients
    assert _callback(browser, _start(owner)).status_code == 200
    original = _connection()
    provider.exchange.side_effect = ProviderError()
    state = _start(owner)
    response = _callback(browser, state)
    assert response.status_code == 503
    assert CODE not in response.text and state not in response.text
    assert _callback(browser, state).status_code == 400
    assert provider.exchange.call_count == 2
    provider.revoke.assert_not_called()
    _check_status(owner, "connected", SIGNALS)
    current = _connection()
    assert current.access_encrypted == original.access_encrypted
    assert current.refresh_encrypted == original.refresh_encrypted


@pytest.mark.parametrize("mode", ["diary", "demo", "google_health"])
def test_disabled_or_misconfigured_mode_blocks_oauth(monkeypatch, google_config, mode):
    # The mode guard must run before the real provider reads missing settings.
    monkeypatch.setitem(app.dependency_overrides, get_db_session, lambda: Mock())
    database = "mood_demo" if mode == "demo" else "mood_test"
    monkeypatch.setenv("DATABASE_URL", f"postgresql://localhost/{database}")
    monkeypatch.setenv("WEARABLE_MODE", mode)
    if mode == "google_health":
        monkeypatch.delenv("GOOGLE_HEALTH_CLIENT_SECRET")
    with owner_client(app) as owner:
        assert owner.post(START).status_code == 409
        assert owner.post(UNLINK).status_code == 409
        assert _callback(owner, secrets.token_urlsafe(32)).status_code == 409


@pytest.fixture
def google_http(migrated_diary_database, google_config, monkeypatch, caplog) -> Iterator[Mock]:
    """Use the production provider and API dependencies. Intercept only the HTTP boundary."""
    handler = Mock()
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", transport.handle_request)
    caplog.set_level(logging.INFO)

    def server_log(record: logging.LogRecord) -> bool:
        # TestClient logs its outgoing browser URL. Keep server and provider HTTP records.
        return not (
            record.name == "httpx"
            and record.getMessage().startswith(f"HTTP Request: GET http://testserver{CALLBACK}?")
        )

    with caplog.filtering(server_log):
        yield handler


def _check_redaction(output: str, *extra: str) -> None:
    sensitive = (SECRET, CODE, ACCESS, REFRESH, NEW_ACCESS, NEW_REFRESH, PRIVATE_DETAIL)
    for value in (*sensitive, *extra):
        assert value not in output


def _partial_grant() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "token_type": "Bearer",
            "access_token": ACCESS,
            "refresh_token": REFRESH,
            "expires_in": 3600,
            "scope": "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
        },
    )


def _form(google_http: Mock, index: int, endpoint: str) -> dict[str, list[str]]:
    request = google_http.call_args_list[index].args[0]
    assert request.method == "POST"
    assert str(request.url) == f"https://oauth2.googleapis.com/{endpoint}"
    return parse_qs(request.content.decode(), strict_parsing=True)


def _read(
    now: datetime, signal: str, operation: Callable[[str], httpx.Response]
) -> httpx.Response | None:
    """A fresh worker session must rely entirely on persisted consent."""
    with _session_factory()() as session:
        worker = GoogleHealthService(
            GoogleHealthRepository(session, get_owner_user_id()),
            get_google_health_provider(),
            EncryptionService(encryption_key=os.environ["APP_SECRET_ENCRYPTION_KEY"]),
            mode="google_health",
            clock=lambda: now,
        )
        return worker.run_read(signal, operation)


@pytest.mark.parametrize("timeout_after_rotation", [False, True])
def test_consent_survives_restart_and_rotated_credentials_survive_retry(
    google_http: Mock, caplog: pytest.LogCaptureFixture, timeout_after_rotation: bool
) -> None:
    google_http.side_effect = [
        _partial_grant(),
        httpx.Response(
            200,
            json={
                "token_type": "Bearer",
                "access_token": NEW_ACCESS,
                "refresh_token": NEW_REFRESH,
                "expires_in": 1800,
            },
        ),
        httpx.Response(200),
    ]
    with owner_client(app) as owner:
        query = _authorization(owner)
    # End the original API lifespan before the browser returns.
    state = query["state"][0]
    with owner_client(app) as owner, TestClient(app) as browser:
        assert _callback(browser, state).status_code == 200
        assert _callback(browser, state).status_code == 400
        verifier = _form(google_http, 0, "token")["code_verifier"][0]
        digest = hashlib.sha256(verifier.encode()).digest()
        assert query["code_challenge"] == [base64.urlsafe_b64encode(digest).decode().rstrip("=")]
        _check_status(owner, "partial", frozenset({"steps"}))
        saved = _save_entry(owner)

        # Well outside the proactive renewal window, force a 401 on the original access token.
        now = _connection().expires_at - timedelta(minutes=5)
        assert _read(now, "sleep", pytest.fail) is None
        retry = httpx.ReadTimeout(PRIVATE_DETAIL) if timeout_after_rotation else httpx.Response(200)
        read = Mock(side_effect=[httpx.Response(401), retry])
        if timeout_after_rotation:
            with pytest.raises(ProviderError) as failure:
                _read(now, "steps", read)
            assert PRIVATE_DETAIL not in str(failure.value)
        else:
            assert _read(now, "steps", read).status_code == 200
        assert read.call_args_list == [call(ACCESS), call(NEW_ACCESS)]
        assert _form(google_http, 1, "token")["refresh_token"] == [REFRESH]
        assert _connection().expires_at == now + timedelta(minutes=30)

        # A timeout after rotation must not roll back the new token pair.
        resumed = Mock(return_value=httpx.Response(200))
        assert _read(now, "steps", resumed).status_code == 200
        resumed.assert_called_once_with(NEW_ACCESS)
        assert owner.post(UNLINK).json() == {"revocation": "confirmed"}
        assert _form(google_http, 2, "revoke") == {"token": [NEW_REFRESH]}
        assert _read(now, "steps", pytest.fail) is None
        _check_status(owner, "disconnected")
        assert owner.get("/diary").json() == [saved]
    assert google_http.call_count == 3
    _check_redaction(caplog.text, state, verifier)


def test_revocation_survives_restart_and_failed_reconnect_without_blocking_diary(
    google_http: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    google_http.side_effect = [
        _partial_grant(),
        httpx.Response(400, json={"error": "invalid_grant", "error_description": PRIVATE_DETAIL}),
        httpx.Response(
            503, json={"error": "temporarily_unavailable", "error_description": PRIVATE_DETAIL}
        ),
    ]
    with owner_client(app) as owner, TestClient(app) as browser:
        assert _callback(browser, _start(owner)).status_code == 200
        now = _connection().expires_at
        assert _read(now, "steps", pytest.fail) is None
        assert _form(google_http, 1, "token")["refresh_token"] == [REFRESH]

    with owner_client(app) as owner, TestClient(app) as browser:
        _check_status(owner, "reconnect_required")
        assert _read(now, "steps", pytest.fail) is None
        state = _start(owner)
        failed = _callback(browser, state)
        assert failed.status_code == 503
        assert _callback(browser, state).status_code == 400
        assert _form(google_http, 2, "token")["grant_type"] == ["authorization_code"]
        _check_status(owner, "reconnect_required")
        row = _connection()
        assert row.access_encrypted is row.refresh_encrypted is row.verifier_encrypted is None
        assert _read(now, "steps", pytest.fail) is None
        saved = _save_entry(owner)
        assert owner.get("/diary").json() == [saved]
    assert google_http.call_count == 3
    _check_redaction(failed.text + str(failed.headers) + caplog.text, state)
