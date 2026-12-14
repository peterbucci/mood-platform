"""Owner access boundary. All credentials and service results are synthetic."""

import secrets
from unittest.mock import Mock

import pytest
from app.dependencies import get_feature_request_service, get_health_service
from app.main import app
from fastapi.testclient import TestClient
from scripts.seed_recent_requests_features_labels import _demo_database_url


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def test_all_private_operations_require_a_single_bearer(monkeypatch) -> None:
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("OWNER_API_KEY", key)
    public = {
        ("get", "/health/live"),
        ("get", "/health/ready"),
        ("get", "/fitbit/oauth/callback"),
        ("get", "/fitbit/webhook"),
        ("post", "/fitbit/webhook"),
    }
    operations = {
        (verb, path)
        for path, methods in app.openapi()["paths"].items()
        for verb in methods
        if verb in {"get", "post", "patch", "put", "delete"}
    }
    assert public <= operations
    # Also cover unregistered routes. New API paths default to the same protection.
    extra = {
        ("get", "/diary/summary"),
        ("get", "/exports"),
        ("get", "/debug"),
        ("get", "/openapi.json"),
        ("get", "/health/private"),
        ("delete", "/fitbit/webhook"),
        ("post", "/fitbit/oauth/callback"),
    }
    with TestClient(app) as client:
        for verb, path in sorted((operations - public) | extra):
            response = client.request(verb, path)
            assert response.status_code == 401, (verb, path)
            assert response.headers["www-authenticate"] == "Bearer"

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
    if value is None:
        monkeypatch.delenv("OWNER_API_KEY", raising=False)
    else:
        monkeypatch.setenv("OWNER_API_KEY", value)
    with TestClient(app) as client:
        assert client.get("/requests", headers=_bearer(value or "x")).status_code == 503
        assert client.get("/health/live").json() == {"status": "alive"}


def test_demo_and_rotated_keys_cannot_read_write_or_delete(monkeypatch, caplog) -> None:
    service = Mock()
    service.list_requests.return_value = []
    service.create_request.return_value = ("test-id", "pending")
    service.delete_request.return_value = {"id": "test-id"}
    monkeypatch.setitem(app.dependency_overrides, get_feature_request_service, lambda: service)
    owner, demo, replacement = (secrets.token_urlsafe(32) for _ in range(3))
    operations = [
        ("GET", "/requests"),
        ("POST", "/features/request"),
        ("DELETE", "/requests/test-id"),
    ]
    with TestClient(app) as client:
        for current, invalid in [(owner, demo), (replacement, owner)]:
            monkeypatch.setenv("OWNER_API_KEY", current)
            service.reset_mock()
            for method, path in operations:
                response = client.request(method, path, headers=_bearer(invalid))
                assert response.status_code == 401
                assert invalid not in response.text
            assert not service.mock_calls

            for method, path in operations:
                response = client.request(method, path, headers=_bearer(current))
                assert response.status_code == 200
                assert response.headers["cache-control"] == "no-store"
            assert len(service.mock_calls) == len(operations)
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
        _demo_database_url()

    for unsafe in (
        "postgresql://demo@localhost/mood_demo_1",
        "postgresql://demo@127.0.0.1/mood_demo_1",
        "postgresql://demo@localhost/owner",
        "postgresql://demo@localhost/mood_demo?dbname=owner",
    ):
        monkeypatch.setenv("DEMO_DATABASE_URL", unsafe)
        with pytest.raises(ValueError):
            _demo_database_url()

    monkeypatch.setenv("DEMO_DATABASE_URL", "postgresql://demo@localhost/mood_demo_2")
    assert _demo_database_url().database == "mood_demo_2"
