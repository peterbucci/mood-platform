"""The diary projects local watch progress without requesting data or changing predictions."""

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, call
from uuid import uuid4

import httpx
import pytest
from app.dependencies import get_diary_service
from app.main import app
from app.repositories.diary_repository import DiaryRepository
from app.schemas.predictors import COMPLETION_VERSION, COMPLETION_WINDOW, VERSION
from app.services.diary_service import DiaryService
from fastapi.testclient import TestClient
from owner_client import owner_client

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/utils/fixtures/wearableSignals.json"
START = datetime(2026, 1, 15, 10, tzinfo=UTC)
SYNCED = START + timedelta(minutes=4)
DEADLINE = START + COMPLETION_WINDOW
SIGNALS = ["steps", "heart_rate", "sleep"]


@pytest.fixture
def row() -> dict:
    examples = json.loads(FIXTURE.read_text(encoding="utf-8"))
    original = examples["current"]
    original["signals"]["steps"].update(observed_minutes=30, coverage=1.0)
    original["signals"]["heart_rate"] = examples["missing"]["signals"]["heart_rate"] | {
        "source": None,
        "available_at": None,
        "missing_reason": "absent",
    }
    del original["predictors"]["mean_heart_rate_bpm"]
    return {
        "entry_id": uuid4(),
        "schema_version": 1,
        "revision": 1,
        "retrospective": False,
        "pilot_excluded": False,
        "cutoff": START,
        "extractor_version": VERSION,
        "fulfilled_at": START + timedelta(minutes=1),
        "data": original,
        "availability_cutoff": DEADLINE,
        "completion_version": COMPLETION_VERSION,
        "finalized_at": None,
        "completed_data": None,
        "preview": None,
        "grant_id": uuid4(),
        "granted": SIGNALS,
        "request_signals": [],
    }


def late() -> dict:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))["current"]
    data["signals"]["steps"].update(observed_minutes=30, coverage=1.0)
    data["signals"]["heart_rate"].update(
        observed_minutes=30, coverage=1.0, available_at=SYNCED.isoformat()
    )
    return data | {
        "completion_version": COMPLETION_VERSION,
        "availability_cutoff": SYNCED.isoformat(),
    }


@pytest.fixture
def display(monkeypatch, row) -> Iterator[tuple[TestClient, Mock, Mock]]:
    def no_network(*args, **kwargs):
        pytest.fail("An owner display requested provider data.")

    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/watch_display_test")
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    repo = Mock(spec_set=DiaryRepository(Mock(), uuid4()))
    repo.require_grant = repo.sync_enabled = True
    repo.snapshot_pairs.return_value = [row]
    repo.latest_diary_entry_id.return_value = row["entry_id"]
    repo.watch_connection.return_value = "connected", row["grant_id"], SIGNALS, None
    repo.watch_sync_states.return_value = {}
    clock = Mock(return_value=SYNCED)
    service = DiaryService(repo, VERSION, clock=clock)
    monkeypatch.setitem(app.dependency_overrides, get_diary_service, lambda: service)
    with owner_client(app) as client:
        yield client, repo, clock


def test_new_and_latest_display_use_only_owner_scoped_local_state(display, row):
    client, repo, _ = display
    path = f"/diary/{row['entry_id']}/readings"
    latest = "/diary/readings/latest"
    for route in (path, latest):
        assert client.get(route, headers={"Authorization": ""}).status_code == 401
    assert not repo.mock_calls
    first = client.get(path)
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    assert client.get(latest).json() == first.json()
    reads = [
        call.snapshot_pairs([row["entry_id"]]),
        call.watch_connection(),
        call.watch_sync_states(),
    ]
    assert repo.mock_calls == [*reads, call.latest_diary_entry_id(), *reads]
    assert first.json()["signals"]["steps"]["value"] == 0
    assert first.json()["watch_status"] == {
        "steps": {"state": "ready", "received_later": False},
        "heart_rate": {"state": "waiting", "received_later": False},
        "sleep": {"state": "ready", "received_later": False},
    }
    repo.snapshot_pairs.return_value = []
    assert client.get(path).status_code == 404
    repo.latest_diary_entry_id.return_value = None
    assert client.get(latest).json() is None


def test_late_preview_and_finalization_preserve_the_original_and_export(display, row):
    client, repo, clock = display
    path = f"/diary/{row['entry_id']}"
    original = deepcopy(row["data"])
    row["preview"] = late()
    repo.watch_sync_states.return_value = {"heart_rate": "error"}
    for finalized in (False, True):
        if finalized:
            clock.return_value = DEADLINE
            row.update(
                finalized_at=DEADLINE,
                completed_data=late() | {"availability_cutoff": DEADLINE.isoformat()},
                preview=None,
            )
        result = client.get(f"{path}/readings")
        for private in (
            "test-watch",
            str(row["grant_id"]),
            "note",
            "predictors",
            "request_signals",
        ):
            assert private not in result.text
        shown = result.json()
        assert shown["watch_status"]["heart_rate"] == {"state": "ready", "received_later": True}
        assert shown["signals"]["heart_rate"]["value"] == 72.5
        assert shown["watch_status"]["steps"]["received_later"] is False
        assert shown["cutoff"] == original["cutoff"]
        assert row["data"] == original
        projected = client.get(f"{path}/snapshots").json()
        assert projected["real_time"]["signals"]["heart_rate"]["value"] is None
        if not finalized:
            assert projected["completed"]["signals"] is None


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("disabled", "disabled"),
        ("disabled_at_save", "disabled"),
        ("local_at_save", "disabled"),
        ("denied_at_save", "denied"),
        ("denied", "denied"),
        ("unlinked", "disconnected"),
        ("expired_grant", "reconnect_required"),
        ("replacement", "denied"),
        ("no_grant_at_save", "denied"),
        ("unsupported", "unsupported"),
        ("error", "temporary_error"),
        ("absent", "waiting"),
    ],
)
def test_gaps_are_specific_and_never_hide_a_genuine_zero(display, row, change, expected):
    client, repo, _ = display
    if change == "disabled":
        repo.sync_enabled = False
    elif change == "disabled_at_save":
        row["request_signals"] = None
    elif change == "local_at_save":
        row.update(grant_id=None, request_signals=None)
    elif change == "denied_at_save":
        row["granted"] = ["steps", "sleep"]
    elif change == "denied":
        repo.watch_connection.return_value = "connected", row["grant_id"], ["steps"], None
    elif change == "unlinked":
        repo.watch_connection.return_value = None
    elif change == "expired_grant":
        repo.watch_connection.return_value = "connected", row["grant_id"], SIGNALS, SYNCED
    elif change == "replacement":
        repo.watch_connection.return_value = "connected", uuid4(), SIGNALS, None
    elif change == "no_grant_at_save":
        row.update(grant_id=None, granted=[], request_signals=None)
    else:
        repo.watch_sync_states.return_value = {"heart_rate": change}
    if expected in ("denied", "disconnected", "reconnect_required") or change in (
        "local_at_save",
        "disabled_at_save",
    ):
        row["preview"] = late()
    data = client.get("/diary/readings/latest").json()
    assert data["signals"]["steps"]["value"] == 0
    assert data["watch_status"]["steps"]["state"] == "ready"
    assert data["signals"]["heart_rate"]["value"] is None
    assert data["watch_status"]["heart_rate"] == {"state": expected, "received_later": False}


def test_a_partial_but_eligible_late_reading_remains_visible(display, row):
    client, repo, _ = display
    row["preview"] = late()
    row["preview"]["signals"]["heart_rate"].update(observed_minutes=24, coverage=0.8)
    for enabled, expected in [(True, "waiting"), (False, "disabled")]:
        repo.sync_enabled = enabled
        data = client.get("/diary/readings/latest").json()
        assert data["signals"]["heart_rate"]["value"] == 72.5
        assert data["watch_status"]["heart_rate"] == {"state": expected, "received_later": True}
        assert data["status"] == "partial"


def test_stale_data_and_unfinished_jobs_stop_waiting_at_the_observation_deadline(display, row):
    client, repo, clock = display
    path = "/diary/readings/latest"
    row["data"]["signals"]["heart_rate"].update(
        source="test-watch",
        value=68,
        observed_minutes=24,
        coverage=0.8,
        missing_reason="stale",
        latest_at="2026-01-15T09:54:00Z",
        available_at=START.isoformat(),
    )
    assert client.get(path).json()["watch_status"]["heart_rate"]["state"] == "waiting"
    clock.return_value = DEADLINE
    repo.watch_sync_states.return_value = {"heart_rate": "error"}
    data = client.get(path).json()
    assert data["watch_status"]["heart_rate"]["state"] == "expired"
    assert data["status"] == "partial" and data["signals"]["heart_rate"]["value"] == 68
    row["preview"] = late()
    assert client.get(path).json()["watch_status"]["heart_rate"]["state"] == "ready"
    row.update(fulfilled_at=None, data=None, preview=None)
    repo.watch_sync_states.return_value = {}
    for now, status, state in [(SYNCED, "pending", "waiting"), (DEADLINE, "missing", "expired")]:
        clock.return_value = now
        data = client.get(path).json()
        assert data["status"] == status and data["signals"] is None
        assert all(item["state"] == state for item in data["watch_status"].values())


def test_an_invalid_preview_cannot_replace_real_time_measurements_or_leak_data(display, row):
    client, _, _ = display
    path = "/diary/readings/latest"
    original = client.get(path).json()
    unsafe = late()
    unsafe["signals"]["heart_rate"]["latest_at"] = "2026-01-15T10:01:00Z"
    for invalid in (
        unsafe,
        late() | {"availability_cutoff": DEADLINE.isoformat()},
        late() | {"cutoff": (START + timedelta(seconds=1)).isoformat()},
        late() | {"note": "synthetic-private"},
        late() | {"predictors": {"stress": 7}},
    ):
        row["preview"] = invalid
        assert client.get(path).json() == original


def test_unpaired_entries_retain_original_display_without_follow_up(display, row):
    client, repo, _ = display
    row["completion_version"] = None
    repo.snapshot_rows.return_value = [(1, START, False, VERSION, SYNCED, row["data"])]
    first = client.get(f"/diary/{row['entry_id']}/snapshot").json()
    assert client.get("/diary/readings/latest").json() == first | {"watch_status": None}
    repo.watch_connection.assert_not_called()
    repo.watch_sync_states.assert_not_called()
