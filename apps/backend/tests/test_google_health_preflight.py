"""Local server preflight must leave no owner, diary data or OAuth state behind."""

import asyncio
import logging
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
import sqlalchemy as sa
from app import check_google_health as preflight
from app.db.models import GoogleHealthConnection, MoodDeletion, MoodEntry, MoodSnapshot, User
from app.db.session import _session_factory
from app.dependencies import get_db_session, get_integration_settings_repository
from app.main import app, lifespan
from cryptography.fernet import Fernet


@pytest.fixture
def synthetic(monkeypatch, caplog):
    def no_network(*args, **kwargs):
        pytest.fail("Unexpected external HTTP request")

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", no_network)

    async def local(scope, receive, send):
        assert scope["server"] == ("127.0.0.1", 8000)
        async with lifespan(app) as state:
            scope["state"] = state
            await app(scope, receive, send)

    monkeypatch.setattr(
        httpx, "AsyncHTTPTransport", lambda *, trust_env: httpx.ASGITransport(app=local)
    )
    values = {
        "GOOGLE_HEALTH_CLIENT_SECRET": "synthetic-client-secret",
        "GOOGLE_HEALTH_CLIENT_ID": "synthetic.apps.googleusercontent.com",
        "GOOGLE_HEALTH_REDIRECT_URI": "https://diary.example.org/google-health/oauth/callback",
        "OWNER_USER_ID": str(uuid4()),
        "OWNER_API_KEY": "owner-" + uuid4().hex,
        "APP_SECRET_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("WEARABLE_MODE", "google_health")
    return (*values.values(), "invalid-probe", "access_denied")


def test_routes_use_private_status_and_reject_an_invalid_callback(synthetic, monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/synthetic")
    repository = Mock()
    repository.wearable_configuration.return_value = ("synthetic", False)
    repository.google_health_status.return_value = None
    overrides = app.dependency_overrides
    monkeypatch.setitem(overrides, get_integration_settings_repository, lambda: repository)
    monkeypatch.setitem(overrides, get_db_session, lambda: Mock())
    assert asyncio.run(preflight._check_routes())
    repository.google_health_status.assert_called_once()
    repository.google_health_status.return_value = ("connected", ["steps"], None)
    assert not asyncio.run(preflight._check_routes())
    repository.wearable_configuration.return_value = ("mood_demo", False)
    assert not asyncio.run(preflight._check_routes())
    for private in synthetic:
        assert private not in caplog.text


def test_diary_mode_stops_before_database_access(synthetic, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/synthetic")
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    monkeypatch.setattr(preflight, "_session_factory", pytest.fail)
    assert preflight.main() == 1
    assert "preflight failed" in capsys.readouterr().out


def test_worker_checks_mode_and_live_health_without_owner_access(synthetic, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/synthetic")
    monkeypatch.delenv("OWNER_API_KEY")
    monkeypatch.setattr(preflight, "_session_factory", pytest.fail)
    requests = []

    def health(request):
        requests.append(request)
        return httpx.Response(200, json={"status": "ok" if len(requests) == 1 else "shutting_down"})

    monkeypatch.setattr(
        httpx, "AsyncHTTPTransport", lambda *, trust_env: httpx.MockTransport(health)
    )
    assert preflight.main(worker=True) == 0
    assert preflight.main(worker=True) == 1
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    assert preflight.main(worker=True) == 1
    assert len(requests) == 2
    assert all(str(r.url) == "http://127.0.0.1:3001/healthz" for r in requests)
    assert all("authorization" not in r.headers for r in requests)


def test_rollback_on_success_and_on_failure_after_write(
    migrated_diary_database, synthetic, monkeypatch, caplog, capsys
):
    def counts():
        with _session_factory()() as session:
            tables = (User, MoodEntry, MoodSnapshot, MoodDeletion, GoogleHealthConnection)
            return tuple(session.scalar(sa.select(sa.func.count()).select_from(t)) for t in tables)

    before = counts()
    assert preflight.main() == 0
    assert counts() == before
    get = preflight.DiaryService.get
    observed = []

    def fail_after_read(service, entry_id):
        observed.append(get(service, entry_id).energy)
        raise RuntimeError("synthetic-private-failure")

    monkeypatch.setattr(preflight.DiaryService, "get", fail_after_read)
    assert preflight.main() == 1
    assert observed == [4]
    assert counts() == before
    output = capsys.readouterr()
    assert "rolled back" in output.out and "failed during synthetic diary check-in" in output.out
    for private in (*synthetic, "synthetic-private-failure"):
        assert private not in output.out + output.err + caplog.text
