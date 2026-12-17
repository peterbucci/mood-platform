"""Run actual API lifespans and worker startup with synthetic settings and no provider."""

import os
import secrets
import traceback
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
import pytest
from app import worker
from app.db.models import WearableSyncState
from app.dependencies import get_diary_service, get_integration_settings_repository
from app.main import app
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from owner_client import owner_client


@pytest.fixture
def isolated(monkeypatch):
    def forbid_network(*args, **kwargs):
        pytest.fail("Startup attempted provider I/O")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbid_network)
    repository = Mock()
    repository.wearable_configuration.return_value = ("owner", False)
    repository.google_health_status.return_value = None
    monkeypatch.setitem(
        app.dependency_overrides, get_integration_settings_repository, lambda: repository
    )
    monkeypatch.setattr(worker, "build_session_factory", Mock())
    monkeypatch.setattr(worker, "run_worker", Mock())
    monkeypatch.setattr(worker.logging, "basicConfig", Mock())
    with patch.dict(os.environ, {"DATABASE_URL": "postgresql://localhost/owner"}, clear=True):
        yield repository


@pytest.fixture
def google(isolated):
    os.environ.update(
        WEARABLE_MODE="google_health",
        GOOGLE_HEALTH_CLIENT_ID="synthetic-private.apps.googleusercontent.com",
        GOOGLE_HEALTH_CLIENT_SECRET="synthetic-private-secret",
        GOOGLE_HEALTH_REDIRECT_URI="https://diary.example.org/google-health/oauth/callback",
        APP_SECRET_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )


@pytest.mark.parametrize(
    "name, value",
    [
        ("OWNER_API_KEY", None),
        ("OWNER_API_KEY", "synthetic-private"),
        ("OWNER_API_KEY", "replace-with-strong-random-value"),
        ("OWNER_USER_ID", "synthetic-private"),
        ("DATABASE_URL", None),
        ("DATABASE_URL", "synthetic-private"),
        ("DATABASE_URL", "postgresql://owner:synthetic-private@localhost:bad/mood"),
        ("DATABASE_URL", "postgresql://localhost/mood_demo?dbname=synthetic-private"),
        ("WEARABLE_MODE", "synthetic-private"),
        ("WEARABLE_MODE", "demo"),
    ],
)
def test_core_errors_stop_startup_without_disclosing_values(isolated, name, value, caplog):
    key = secrets.token_urlsafe(32)
    os.environ["OWNER_API_KEY"] = key
    if value is None:
        os.environ.pop(name)
    else:
        os.environ[name] = value
    with pytest.raises(RuntimeError, match=name) as exc, TestClient(app):
        pytest.fail("An unsafe configuration reached the request loop")
    trace = "".join(traceback.format_exception(exc.value))
    if name != "OWNER_API_KEY":
        with pytest.raises(RuntimeError, match=name) as exc:
            worker.main()
        worker.build_session_factory.assert_not_called()
        trace += "".join(traceback.format_exception(exc.value))
    assert key not in trace + caplog.text
    assert "synthetic-private" not in trace + caplog.text


@pytest.mark.parametrize(
    "mode, database, expected",
    [
        (None, "owner", "disconnected"),
        ("diary", "owner", "disconnected"),
        (None, "mood_demo", "demo"),
        ("demo", "mood_demo_1", "demo"),
        ("google_health", "mood_demo", "demo"),
    ],
)
def test_offline_modes_need_no_wearable_secrets(isolated, mode, database, expected, caplog):
    if mode:
        os.environ["WEARABLE_MODE"] = mode
    os.environ["DATABASE_URL"] = f"postgresql://localhost/{database}"
    isolated.wearable_configuration.return_value = (database, False)
    with owner_client(app) as client:
        assert client.get("/wearables/status").json() == {"status": expected}
    assert worker.main() == 0
    assert worker.run_worker.call_args.kwargs["diary_extractor"] is None
    assert "GOOGLE_HEALTH_CLIENT_SECRET" not in caplog.text
    if mode == "google_health":
        assert "disabled on a demo database" in caplog.text
    else:
        assert not caplog.records


def test_disabled_google_and_retired_tuning_cannot_block_existing_owner(isolated, caplog):
    os.environ.update(
        FITBIT_CLIENT_ID="synthetic-private",
        FITBIT_WEBHOOK_COALESCE_SECONDS="broken",
        GOOGLE_HEALTH_REDIRECT_URI="synthetic-private",
        APP_SECRET_ENCRYPTION_KEY="synthetic-private",
    )
    with owner_client(app) as client:
        assert client.get("/wearables/status").json() == {"status": "migration_required"}
    assert worker.main() == 0
    assert not caplog.records
    isolated.get_settings.assert_not_called()


def test_missing_google_settings_report_every_field_and_leave_diary_available(
    isolated, monkeypatch, caplog
):
    os.environ.update(WEARABLE_MODE="google_health", FITBIT_CLIENT_SECRET="synthetic-private")
    diary = Mock()
    diary.history.return_value = []
    monkeypatch.setitem(app.dependency_overrides, get_diary_service, lambda: diary)
    with owner_client(app) as client:
        response = client.get("/wearables/status")
        assert response.json() == {
            "status": "invalid_settings",
            "setup_issues": ["client_id", "client_secret", "redirect_uri", "encryption_key"],
        }
        assert response.headers["cache-control"] == "no-store"
        assert client.get("/diary").json() == []
        assert client.get("/fitbit/oauth/start").status_code == 410
        client.headers.clear()
        assert client.get("/wearables/status").status_code == 401
    assert worker.main() == 0
    for name in (
        "GOOGLE_HEALTH_CLIENT_ID",
        "GOOGLE_HEALTH_CLIENT_SECRET",
        "GOOGLE_HEALTH_REDIRECT_URI",
        "APP_SECRET_ENCRYPTION_KEY",
    ):
        assert caplog.text.count(name) == 2  # Once per process.
    assert "synthetic-private" not in caplog.text


@pytest.mark.parametrize(
    "name, value",
    [
        ("GOOGLE_HEALTH_CLIENT_ID", "  "),
        ("GOOGLE_HEALTH_CLIENT_SECRET", "synthetic-private\nsecret"),
        ("APP_SECRET_ENCRYPTION_KEY", "synthetic-private"),
        pytest.param(
            "APP_SECRET_ENCRYPTION_KEY",
            Fernet.generate_key().decode() + "synthetic-private",
            id="fernet-key-with-trailing-text",
        ),
        ("GOOGLE_HEALTH_REDIRECT_URI", "http://localhost.example.org/callback"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://synthetic-private@diary.example.org/callback"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://diary.example.org:bad/callback"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://diary.example.org/callback?key=synthetic-private"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://diary.example.org/callback#synthetic-private"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://diary.example.org/../callback"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://diary.example.org/fitbit/oauth/callback"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://diary.example.org/other/callback"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://[::1/callback"),
        ("GOOGLE_HEALTH_REDIRECT_URI", "https://192.0.2.1/callback"),
    ],
)
def test_malformed_google_settings_are_redacted(google, name, value, caplog):
    os.environ[name] = value
    expected = {
        "GOOGLE_HEALTH_CLIENT_ID": "client_id",
        "GOOGLE_HEALTH_CLIENT_SECRET": "client_secret",
        "GOOGLE_HEALTH_REDIRECT_URI": "redirect_uri",
        "APP_SECRET_ENCRYPTION_KEY": "encryption_key",
    }
    with owner_client(app) as client:
        assert client.get("/wearables/status").json() == {
            "status": "invalid_settings",
            "setup_issues": [expected[name]],
        }
    assert name in caplog.text
    assert "synthetic-private" not in caplog.text
    assert os.environ["APP_SECRET_ENCRYPTION_KEY"] not in caplog.text


def test_sync_setup_issues_reflect_the_running_server_until_restart(google, isolated):
    os.environ.update(GOOGLE_HEALTH_SYNC="synthetic-private", GOOGLE_HEALTH_TIME_ZONE="bad/zone")
    with owner_client(app) as client:
        os.environ["GOOGLE_HEALTH_SYNC"] = "true"
        assert client.get("/wearables/status").json() == {
            "status": "invalid_settings",
            "setup_issues": ["sync"],
        }
    with owner_client(app) as client:
        assert client.get("/wearables/status").json() == {
            "status": "invalid_settings",
            "setup_issues": ["time_zone"],
        }
    isolated.google_health_status.assert_not_called()
    isolated.sync_states.assert_not_called()


def test_status_distinguishes_old_import_from_old_measurement_and_hides_ungranted_times(
    google, isolated
):
    os.environ["GOOGLE_HEALTH_SYNC"] = "true"
    now = datetime.now(UTC).replace(microsecond=0)
    old = now - timedelta(hours=3)
    isolated.google_health_status.return_value = ("connected", ["steps", "heart_rate"], None)
    isolated.sync_states.return_value = {
        name: WearableSyncState(
            signal=name,
            status="ok",
            last_success_at=old if name == "steps" else now,
            latest_reading_at=old,
        )
        for name in ("steps", "heart_rate", "sleep")
    }
    with owner_client(app) as client:
        response = client.get("/wearables/status")
        assert response.json() == {
            "status": "partial",
            "google_health": True,
            "granted": ["steps", "heart_rate"],
            "sync": {
                "steps": {
                    "status": "stale",
                    "stale_reason": "sync",
                    "last_success_at": old.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "latest_reading_at": old.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                "heart_rate": {
                    "status": "stale",
                    "stale_reason": "reading",
                    "last_success_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "latest_reading_at": old.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                "sleep": {"status": "denied"},
            },
        }


@pytest.mark.parametrize(
    "origin", ["https://diary.example.org", "http://localhost:8000", "http://127.0.0.1:8000"]
)
def test_valid_google_configuration_is_not_consent(google, origin, caplog):
    os.environ["GOOGLE_HEALTH_REDIRECT_URI"] = f"{origin}/google-health/oauth/callback"
    with owner_client(app) as client:
        assert client.get("/wearables/status").json() == {
            "status": "disconnected",
            "google_health": True,
            "granted": [],
        }
    os.environ["FITBIT_CLIENT_ID"] = "synthetic-private"
    with owner_client(app) as client:
        assert client.get("/wearables/status").json() == {
            "status": "migration_required",
            "google_health": True,
            "granted": [],
        }
    assert worker.main() == 0
    assert not caplog.records


def test_invalid_google_settings_still_allow_a_check_in(monkeypatch, migrated_diary_database):
    monkeypatch.setenv("WEARABLE_MODE", "google_health")
    monkeypatch.delenv("GOOGLE_HEALTH_CLIENT_SECRET", raising=False)
    with owner_client(app) as client:
        status = client.get("/wearables/status").json()
        assert status["status"] == "invalid_settings" and "client_secret" in status["setup_issues"]
        saved = client.post(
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
        assert client.get("/diary").json() == [saved.json()]
