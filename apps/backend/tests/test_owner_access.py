"""Owner access boundary. All credentials and service results are synthetic."""

import asyncio
import secrets
from unittest.mock import MagicMock, Mock, call
from uuid import uuid4

import pytest
from app.dependencies import get_diary_service, get_health_service
from app.main import app
from app.middleware.owner import GOOGLE_CALLBACK_PATH, OwnerAccessMiddleware
from fastapi.testclient import TestClient
from uvicorn.protocols.utils import get_path_with_query_string

from scripts import seed_recent_requests_features_labels as seeder


@pytest.fixture(autouse=True)
def local_api(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/owner_test")
    monkeypatch.setenv("OWNER_API_KEY", secrets.token_urlsafe(32))
    monkeypatch.delenv("WEARABLE_MODE", raising=False)


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def test_google_callback_query_is_removed_from_uvicorn_access_log() -> None:
    query = b"code=synthetic-code&state=synthetic-state"
    original = {
        "type": "http",
        "method": "GET",
        "path": GOOGLE_CALLBACK_PATH,
        "raw_path": GOOGLE_CALLBACK_PATH.encode("ascii"),
        "query_string": query,
    }
    logged = []

    async def callback(scope, receive, send):
        assert scope["google_health_query"] == query
        assert scope["query_string"] == b""
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def send(message):
        logged.append(get_path_with_query_string(original))

    asyncio.run(OwnerAccessMiddleware(callback)(original, pytest.fail, send))
    assert logged == [GOOGLE_CALLBACK_PATH]
    assert query not in original.values()


def test_all_private_operations_require_a_single_bearer(monkeypatch) -> None:
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("OWNER_API_KEY", key)
    public = {
        ("get", "/health/live"),
        ("get", "/health/ready"),
        ("get", "/google-health/oauth/callback"),
    }
    operations = {
        (verb, path)
        for path, methods in app.openapi()["paths"].items()
        for verb in methods
        if verb in {"get", "post", "patch", "put", "delete"}
    }
    assert public <= operations
    # Also cover routes outside OpenAPI, including retired provider callbacks.
    extra = {
        ("get", "/diary/summary"),
        ("get", "/wearables/status"),
        ("get", "/exports"),
        ("get", "/debug"),
        ("get", "/docs"),
        ("get", "/openapi.json"),
        ("get", "/health/private"),
        ("get", "/health/live/"),
        ("post", "/health/ready"),
        ("head", "/health/live"),
        ("get", "/fitbit/webhook"),
        ("post", "/fitbit/webhook"),
        ("get", "/fitbit/oauth/callback"),
        ("get", "/google-health/oauth/callback/"),
        ("post", "/google-health/oauth/callback"),
        ("head", "/google-health/oauth/callback"),
    }
    with TestClient(app) as client:
        for verb, path in sorted((operations - public) | extra):
            response = client.request(verb, path)
            assert response.status_code == 401, (verb, path)
            assert response.headers["www-authenticate"] == "Bearer"
            assert response.headers["cache-control"] == "no-store"

        probe = client.get("/owner/session", headers=_bearer(key))
        assert probe.status_code == 204
        assert probe.content == b""

        for headers in (
            {"Authorization": key},
            {"Authorization": f"Basic {key}"},
            {"X-Owner-Key": key},
            [("Authorization", f"Bearer {key}"), ("Authorization", f"Bearer {key}")],
        ):
            response = client.get("/requests", headers=headers)
            assert response.status_code == 401
            assert key not in response.text


@pytest.mark.parametrize("value", [None, "", "replace-with-strong-random-value", "too-short"])
def test_no_permissive_default(monkeypatch, value: str | None) -> None:
    with TestClient(app) as client:
        # Keep enforcing the boundary if the key is removed after successful startup.
        if value is None:
            monkeypatch.delenv("OWNER_API_KEY", raising=False)
        else:
            monkeypatch.setenv("OWNER_API_KEY", value)
        for method, path in (
            ("GET", "/wearables/status"),
            ("POST", "/diary"),
            ("DELETE", f"/diary/{uuid4()}"),
        ):
            assert client.request(method, path, headers=_bearer(value or "x")).status_code == 503
        assert client.get("/health/live").json() == {"status": "alive"}


def test_demo_and_rotated_keys_cannot_read_write_or_delete(monkeypatch, caplog) -> None:
    service = Mock()
    service.history.return_value = []
    monkeypatch.setitem(app.dependency_overrides, get_diary_service, lambda: service)
    owner, demo, replacement = (secrets.token_urlsafe(32) for _ in range(3))
    prompt_id, entry_id = uuid4(), uuid4()
    operations = [
        ("GET", "/diary", 200),
        ("POST", f"/diary/prompts/{prompt_id}/skip", 204),
        ("DELETE", f"/diary/{entry_id}", 204),
    ]
    with TestClient(app) as client:
        for current, invalid in [(owner, demo), (replacement, owner)]:
            monkeypatch.setenv("OWNER_API_KEY", current)
            service.reset_mock()
            for method, path, _ in operations:
                response = client.request(method, path, headers=_bearer(invalid))
                assert response.status_code == 401
                assert invalid not in response.text
            # An invalid key is rejected before parsing untrusted input.
            response = client.post(
                "/diary",
                content=b"{",
                headers={**_bearer(invalid), "Content-Type": "application/json"},
            )
            assert response.status_code == 401
            assert not service.mock_calls

            for method, path, expected in operations:
                response = client.request(method, path, headers=_bearer(current))
                assert response.status_code == expected
                assert response.headers["cache-control"] == "no-store"
            assert service.mock_calls == [
                call.history(20, 0),
                call.skip(prompt_id),
                call.delete(entry_id),
            ]
    assert all(token not in caplog.text for token in (owner, demo, replacement))


def test_readiness_hides_driver_details(monkeypatch) -> None:
    service = Mock()
    service.get_readiness.return_value = (False, {"redis": "ok", "postgres": "internal error"})
    monkeypatch.setitem(app.dependency_overrides, get_health_service, lambda: service)
    with TestClient(app) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"postgres": "unavailable", "redis": "ok"},
    }


def test_demo_requires_separate_database_even_with_different_credentials(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://owner@localhost/mood_demo_1")
    monkeypatch.delenv("DEMO_DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="DEMO_DATABASE_URL"):
        seeder._demo_database_url()

    for unsafe in (
        "postgresql://demo@localhost/mood_demo_1",
        "postgresql://demo@127.0.0.1/mood_demo_1",
        "postgresql://demo@localhost/owner",
        "postgresql://demo@localhost/mood_demo?dbname=owner",
    ):
        monkeypatch.setenv("DEMO_DATABASE_URL", unsafe)
        with pytest.raises(ValueError):
            seeder._demo_database_url()

    monkeypatch.setenv("DEMO_DATABASE_URL", "postgresql://demo@localhost/mood_demo_2")
    assert seeder._demo_database_url().database == "mood_demo_2"


def test_demo_seeder_checks_connected_database_before_cleanup(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://owner@localhost/private")
    monkeypatch.setenv("DEMO_DATABASE_URL", "postgresql://demo@localhost/mood_demo")
    # Even if a connection is misdirected after validating its URL, no data may be touched.
    session_factory = MagicMock()
    session = session_factory.return_value.__enter__.return_value
    session.scalar.return_value = "private"
    monkeypatch.setattr(seeder.sa, "create_engine", Mock())
    monkeypatch.setattr(seeder.sa.orm, "Session", session_factory)
    config = seeder.SeedConfig(
        count=1,
        days=1,
        user_id=str(uuid4()),
        source="test",
        append=False,
        seed=1,
        fulfilled_ratio=1.0,
    )
    with pytest.raises(ValueError, match="Connected database"):
        seeder.seed_recent_requests_features_labels(config)
    assert len(session.method_calls) == 1
    session.scalar.assert_called_once()
