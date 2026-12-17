"""The detail endpoint reads one stored snapshot, without loading diary answers or a provider."""

import json
import secrets
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, call, patch
from uuid import uuid4

import pytest
from app.dependencies import get_diary_service
from app.main import app
from app.repositories.diary_repository import DiaryRepository
from app.schemas.predictors import VERSION
from app.services.diary_service import DiaryService
from fastapi.testclient import TestClient

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/utils/fixtures/wearableSignals.json"
CUTOFF = datetime(2026, 1, 15, 10, tzinfo=UTC)
FULFILLED = CUTOFF + timedelta(hours=3)


@pytest.fixture
def snapshot_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Mock]]:
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("OWNER_API_KEY", key)
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/snapshot_test")
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    repo = Mock(spec_set=DiaryRepository)
    service = DiaryService(repo, "other-release")
    monkeypatch.setitem(app.dependency_overrides, get_diary_service, lambda: service)
    with (
        patch("httpx.HTTPTransport.handle_request", side_effect=AssertionError("provider request")),
        TestClient(app, headers={"Authorization": f"Bearer {key}"}) as client,
    ):
        yield client, repo


@pytest.mark.parametrize(
    ("example", "status"),
    [("current", "partial"), ("current", "available"), ("missing", "missing")],
)
def test_snapshot_only_returns_display_measurements_and_provenance(
    snapshot_client: tuple[TestClient, Mock], example: str, status: str
) -> None:
    client, repo = snapshot_client
    entry_id = uuid4()
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))[example]
    if status == "available":
        for key in ("steps", "heart_rate"):
            data["signals"][key].update(coverage=1.0, observed_minutes=30, source="demo")
    expected = deepcopy(data["signals"])
    for signal in expected.values():
        if signal["source"] == "test-watch":
            signal["source"] = "wearable"
    del expected["sleep"]["bedtime"]

    repo.snapshot_rows.return_value = [(1, CUTOFF, False, VERSION, FULFILLED, data)]
    response = client.get(f"/diary/{entry_id}/snapshot")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert repo.mock_calls == [call.snapshot_rows(entry_id)]

    assert response.json() == {
        "entry_id": str(entry_id),
        "cutoff": "2026-01-15T10:00:00Z",
        "extractor_version": VERSION,
        "window_start": "2026-01-15T09:30:00Z",
        "window_end": "2026-01-15T10:00:00Z",
        "status": status,
        "signals": expected,
    }


def test_snapshot_distinguishes_missing_entry_from_unfinished_work(
    snapshot_client: tuple[TestClient, Mock],
) -> None:
    client, repo = snapshot_client
    path = f"/diary/{uuid4()}/snapshot"
    repo.snapshot_rows.return_value = []
    assert client.get(path, headers={"Authorization": ""}).status_code == 401
    repo.snapshot_rows.assert_not_called()
    assert client.get(path).status_code == 404
    repo.snapshot_rows.return_value = [(1, CUTOFF, False, "v1", None, None)]
    pending = client.get(path).json()
    assert pending["status"] == "pending"
    assert pending["signals"] is None and pending["extractor_version"] is None


def test_snapshot_does_not_guess_among_unsupported_or_inconsistent_records(
    snapshot_client: tuple[TestClient, Mock], caplog: pytest.LogCaptureFixture
) -> None:
    client, repo = snapshot_client
    entry_id = uuid4()
    path = f"/diary/{entry_id}/snapshot"
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))["current"]
    valid = (1, CUTOFF, False, VERSION, FULFILLED, data)
    old = (1, CUTOFF, False, "v1", FULFILLED, data)
    untrusted = {**data, "raw": {"note": "synthetic-canary", "stress": 4}}
    late = deepcopy(data)
    late["signals"]["steps"]["available_at"] = "2026-01-15T10:00:01Z"
    for rows in [
        [(1, CUTOFF, False, None, None, None)],
        [old],
        [valid, old],
        [(1, CUTOFF, False, VERSION, FULFILLED, untrusted)],
        [(1, CUTOFF, False, VERSION, FULFILLED, late)],
        [(1, CUTOFF, True, VERSION, FULFILLED, data)],
        [(1, CUTOFF - timedelta(seconds=1), False, VERSION, FULFILLED, data)],
    ]:
        repo.snapshot_rows.return_value = rows
        assert client.get(path).json() == {
            "entry_id": str(entry_id),
            "cutoff": rows[0][1].isoformat().replace("+00:00", "Z"),
            "extractor_version": None,
            "window_start": None,
            "window_end": None,
            "signals": None,
            "status": "unavailable",
        }
    assert "synthetic-canary" not in caplog.text
