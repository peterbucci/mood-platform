"""Production HTTP behavior, independently of the isolated legacy router tests."""

from unittest.mock import Mock
from uuid import uuid4

import httpx
import psycopg
import pytest
from app.db.session import get_db_session
from app.dependencies import get_integration_settings_repository
from app.main import app
from app.repositories.integration_settings_repository import (
    IntegrationSettingsRepository,
    IntegrationSettingsRepositoryError,
)
from fastapi.testclient import TestClient
from owner_client import owner_client


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_network(*args, **kwargs):
        pytest.fail("The API attempted an outbound request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    monkeypatch.delenv("WEARABLE_MODE", raising=False)
    for name in (
        "FITBIT_CLIENT_ID",
        "FITBIT_CLIENT_SECRET",
        "FITBIT_REDIRECT_URI",
        "FITBIT_SUBSCRIBER_ID",
        "FITBIT_WEBHOOK_SECRET",
        "APP_SECRET_ENCRYPTION_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_retired_routes_never_redirect_read_settings_or_queue_jobs(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/owner_test")
    monkeypatch.setenv("FITBIT_CLIENT_ID", "synthetic")
    monkeypatch.setenv("FITBIT_CLIENT_SECRET", "unused")
    monkeypatch.setitem(
        app.dependency_overrides, get_db_session, lambda: pytest.fail("Database accessed")
    )
    retired = [
        ("GET", "/fitbit/oauth/start"),
        ("POST", "/fitbit/oauth/start"),
        ("GET", "/fitbit/oauth/status"),
        ("POST", "/fitbit/oauth/unlink"),
        ("GET", "/fitbit/oauth/callback?code=ignored&state=ignored"),
        ("GET", "/fitbit/webhook?verify=ignored"),
        ("POST", "/fitbit/webhook"),
        ("GET", "/fitbit/proxy?path=/1/user/-/profile.json"),
        ("GET", "/settings/fitbit"),
        ("PUT", "/settings/fitbit"),
        ("POST", "/features/request"),
    ]
    with owner_client(app) as owner, TestClient(app) as anonymous:
        assert owner.get("/health/live").status_code == 200
        paths = owner.get("/openapi.json").json()["paths"]
        assert "/wearables/status" in paths
        for method, url in retired:
            assert url.partition("?")[0] not in paths
            assert anonymous.request(method, url).status_code == 401
            response = owner.request(method, url, follow_redirects=False)
            assert response.status_code == 410, (method, url)
            assert "location" not in response.headers
            assert "retired" in response.json()["detail"]


@pytest.mark.parametrize(
    "database, legacy, client_id, status",
    [
        ("owner", False, "", "disconnected"),
        ("owner", True, "", "migration_required"),
        ("owner", False, "old-client", "migration_required"),
        ("mood_demo", False, "", "demo"),
        ("mood_demo_replay_1", False, "", "demo"),
        ("mood_demonstration", False, "", "disconnected"),
    ],
)
def test_owner_status_uses_only_local_evidence(monkeypatch, database, legacy, client_id, status):
    monkeypatch.setenv("DATABASE_URL", f"postgresql://localhost/{database}")
    owner = uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("FITBIT_CLIENT_ID", client_id)
    repository = Mock(spec=IntegrationSettingsRepository)
    repository.wearable_configuration.return_value = (database, legacy)
    monkeypatch.setitem(
        app.dependency_overrides, get_integration_settings_repository, lambda: repository
    )
    with owner_client(app) as client:
        response = client.get(f"/wearables/status?userId={uuid4()}")
        assert response.status_code == 200
        assert response.json() == {"status": status}
        assert response.headers["cache-control"] == "no-store"
    repository.wearable_configuration.assert_called_once_with(owner)
    repository.get_settings.assert_not_called()


def test_status_lookup_failure_is_not_disconnected(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/owner_test")
    repository = Mock(spec=IntegrationSettingsRepository)
    repository.wearable_configuration.side_effect = IntegrationSettingsRepositoryError("private")
    monkeypatch.setitem(
        app.dependency_overrides, get_integration_settings_repository, lambda: repository
    )
    with owner_client(app) as client:
        response = client.get("/wearables/status")
    assert response.status_code == 503
    assert "private" not in response.text


def test_stale_legacy_credentials_leave_diary_writable(monkeypatch, migrated_diary_database):
    owner, other = uuid4(), uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    with psycopg.connect(migrated_diary_database) as connection:
        connection.execute("INSERT INTO users (id) VALUES (%s)", (other,))
        connection.execute(
            """
            INSERT INTO fitbit_tokens (user_id, access_token, refresh_token, scope, expires_at)
            VALUES (%s, 'unused', 'unused', 'sleep', now())
            """,
            (other,),
        )
    with owner_client(app) as client:
        assert client.get("/wearables/status").json() == {"status": "disconnected"}
        monkeypatch.setenv("OWNER_USER_ID", str(other))
        assert client.get("/wearables/status").json() == {"status": "migration_required"}
        monkeypatch.setenv("OWNER_USER_ID", str(owner))
        with psycopg.connect(migrated_diary_database) as connection:
            connection.execute(
                """
                INSERT INTO integration_settings (id, fitbit_client_secret_encrypted)
                VALUES (1, 'unreadable')
                """
            )
        assert client.get("/wearables/status").json() == {"status": "migration_required"}
        body = {
            "client_event_id": str(uuid4()),
            "observed_at": "2026-07-07T14:00:00Z",
            "answered_at": "2026-07-07T14:00:09Z",
            "time_zone": "UTC",
            "source": "personal",
            "questionnaire_version": "v1",
            "energy": 5,
        }
        saved = client.post("/diary", json=body)
        assert saved.status_code == 201
        assert client.get("/diary").json() == [saved.json()]
    with psycopg.connect(migrated_diary_database) as connection:
        assert connection.execute("SELECT count(*) FROM requests").fetchone() == (0,)
        assert connection.execute("SELECT user_id FROM fitbit_tokens").fetchall() == [(other,)]
        assert connection.execute(
            "SELECT fitbit_client_secret_encrypted FROM integration_settings"
        ).fetchone() == ("unreadable",)
