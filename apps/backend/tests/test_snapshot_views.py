"""Owner display and research projections of a frozen observation and its follow-up."""

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, call
from uuid import UUID, uuid4

import pytest
from app.db.models import MeasurementPilot
from app.db.session import _session_factory
from app.dependencies import get_diary_service
from app.main import app
from app.repositories.diary_repository import DiaryRepository
from app.schemas.predictors import COMPLETION_VERSION, VERSION
from app.services.diary_service import DiaryService
from fastapi.testclient import TestClient
from owner_client import owner_client

FIXTURE = Path(__file__).resolve().parents[2] / "frontend/src/utils/fixtures/wearableSignals.json"
START = datetime(2026, 1, 15, 10, tzinfo=UTC)
DEADLINE = START + timedelta(hours=24)
EXPORT = "/diary/snapshots/export"


@pytest.fixture
def record() -> dict:
    examples = json.loads(FIXTURE.read_text(encoding="utf-8"))
    late = examples["current"]
    earlier = deepcopy(late)
    earlier["signals"]["heart_rate"] = examples["missing"]["signals"]["heart_rate"] | {
        "missing_reason": "absent",
        "source": None,
        "available_at": None,
    }
    del earlier["predictors"]["mean_heart_rate_bpm"]
    late["signals"]["heart_rate"]["available_at"] = "2026-01-15T10:04:00Z"
    late.update(completion_version=COMPLETION_VERSION, availability_cutoff=DEADLINE.isoformat())
    return {
        "entry_id": uuid4(),
        "schema_version": 1,
        "revision": 2,
        "retrospective": False,
        "pilot_excluded": False,
        "cutoff": START,
        "extractor_version": VERSION,
        "fulfilled_at": START + timedelta(minutes=8),
        "data": earlier,
        "availability_cutoff": DEADLINE,
        "completion_version": COMPLETION_VERSION,
        "finalized_at": DEADLINE + timedelta(minutes=3),
        "completed_data": late,
    }


@pytest.fixture
def paired_client(
    monkeypatch: pytest.MonkeyPatch, record: dict
) -> Iterator[tuple[TestClient, Mock]]:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/snapshot_test")
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    repo = Mock(spec_set=DiaryRepository)
    repo.snapshot_pairs.return_value = [record]
    service = DiaryService(repo, "another-extractor")
    monkeypatch.setitem(app.dependency_overrides, get_diary_service, lambda: service)
    with owner_client(app) as client:
        yield client, repo


def test_owner_display_and_export_keep_late_inputs_separate(paired_client, record):
    client, repo = paired_client
    entry = record["entry_id"]
    path = f"/diary/{entry}/snapshots"
    selection = {"entry_ids": [str(entry)]}
    assert client.get(path, headers={"Authorization": ""}).status_code == 401
    assert client.post(EXPORT, headers={"Authorization": ""}, json=selection).status_code == 401
    for invalid in ([], [str(entry)] * 2, [str(uuid4()) for _ in range(101)]):
        assert client.post(EXPORT, json={"entry_ids": invalid}).status_code == 422
    assert client.post(EXPORT, json=selection | {"owner": str(uuid4())}).status_code == 422
    repo.snapshot_pairs.assert_not_called()

    shown = client.get(path)
    exported = client.post(EXPORT, json=selection)
    assert repo.mock_calls == [call.snapshot_pairs([entry]), call.snapshot_pairs([entry])]
    for response in (shown, exported):
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        for private in ("test-watch", "note", "stress", "emotions", "answered_at", "delivered_at"):
            assert private not in response.text
    assert "predictors" not in shown.text and "ineligibility_reason" not in shown.text
    pair = shown.json()
    assert pair["observed_at"] == "2026-01-15T10:00:00Z"
    assert pair["real_time"]["availability_cutoff"] == pair["observed_at"]
    assert pair["real_time"]["signals"]["heart_rate"]["value"] is None
    follow_up = pair["completed"]
    assert follow_up["completion_version"] == COMPLETION_VERSION
    assert follow_up["availability_cutoff"] == "2026-01-16T10:00:00Z"
    assert follow_up["finalized_at"] == "2026-01-16T10:03:00Z"
    assert follow_up["signals"]["heart_rate"]["available_at"] == "2026-01-15T10:04:00Z"
    assert follow_up["signals"]["heart_rate"]["value"] == 72.5
    assert follow_up["window_start"] == pair["real_time"]["window_start"]
    assert follow_up["window_end"] == pair["real_time"]["window_end"]
    export = exported.json()
    assert export["format"] == "wearable-snapshots-v1" and export["default_view"] == "real_time"
    (row,) = export["rows"]
    assert row["revision"] == 2 and row["entry_id"] == str(entry)
    expected = {"steps_per_observed_minute": 0, "sleep_minutes": 427.75}
    assert row["real_time"]["predictors"] == expected
    assert row["completed"]["predictors"] == expected | {"mean_heart_rate_bpm": 72.5}


def test_malformed_follow_up_never_changes_or_substitutes_for_the_original(paired_client, record):
    client, _ = paired_client
    selection = {"entry_ids": [str(record["entry_id"])]}
    baseline = client.post(EXPORT, json=selection).json()["rows"][0]["real_time"]
    late = record["completed_data"]
    for changes in (
        {"completion_version": "unknown"},
        {"availability_cutoff": DEADLINE + timedelta(seconds=1)},
        {"finalized_at": DEADLINE - timedelta(seconds=1)},
        {"completed_data": late | {"availability_cutoff": START.isoformat()}},
        {"completed_data": late | {"note": "synthetic-canary"}},
        {"completed_data": late | {"predictors": {"stress": 2}}},
    ):
        with pytest.MonkeyPatch.context() as patch:
            for key, value in changes.items():
                patch.setitem(record, key, value)
            row = client.post(EXPORT, json=selection).json()["rows"][0]
            assert row["real_time"] == baseline
            assert row["completed"]["status"] == "unavailable"
            assert row["completed"]["signals"] is None and row["completed"]["predictors"] == {}
    record["data"]["signals"]["heart_rate"] = late["signals"]["heart_rate"]
    record["data"]["predictors"] = late["predictors"]
    real_time = client.post(EXPORT, json=selection).json()["rows"][0]["real_time"]
    assert real_time["status"] == "unavailable" and real_time["predictors"] == {}


def test_retrospective_legacy_and_unpaired_entries_stay_distinct(paired_client, record):
    client, _ = paired_client
    path = f"/diary/{record['entry_id']}/snapshots"
    selection = {"entry_ids": [str(record["entry_id"])]}
    record.update(
        completion_version=None, availability_cutoff=None, finalized_at=None, completed_data=None
    )
    pair = client.get(path).json()
    assert pair["real_time"]["status"] == "partial" and pair["completed"]["status"] == "unavailable"
    record["retrospective"] = True
    record["data"].update(
        predictors={}, analysis_eligible=False, ineligibility_reason="retrospective"
    )
    row = client.post(EXPORT, json=selection).json()["rows"][0]
    assert row["retrospective"] and row["completed"]["status"] == "unavailable"
    assert row["real_time"]["ineligibility_reason"] == "retrospective"
    assert row["real_time"]["predictors"] == {}
    record.update(schema_version=0, retrospective=None)
    assert client.get(path).json()["real_time"]["status"] == "unavailable"
    assert client.post(EXPORT, json=selection).status_code == 409


def test_snapshot_selection_rechecks_owner_pilot_and_deletion(
    migrated_diary_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    monkeypatch.setenv("PGTZ", "America/New_York")
    with owner_client(app) as client:
        payload = {
            "questionnaire_version": "v1",
            "source": "personal",
            "time_zone": "UTC",
            "observed_at": START.isoformat(),
            "answered_at": START.isoformat(),
            "client_event_id": str(uuid4()),
            "energy": 4,
            "note": "synthetic-private",
        }
        entry = client.post("/diary", json=payload).json()["id"]
        path = f"/diary/{entry}/snapshots"
        selection = {"entry_ids": [entry]}
        with monkeypatch.context() as other:
            other.setenv("OWNER_USER_ID", str(uuid4()))
            assert client.get(path).status_code == 404
            assert client.post(EXPORT, json=selection).status_code == 404
        result = client.post(EXPORT, json=selection)
        assert result.status_code == 200 and "synthetic-private" not in result.text
        (pair,) = result.json()["rows"]
        assert pair["real_time"]["status"] == pair["completed"]["status"] == "pending"
        assert pair["completed"]["availability_cutoff"] == "2026-01-16T10:00:00Z"
        manifest = {UUID(entry): pair["revision"]}
        with _session_factory().begin() as session:
            assert DiaryRepository(session, owner).manifest_current(manifest)
            session.add(
                MeasurementPilot(
                    user_id=owner,
                    device_id=uuid4(),
                    questionnaire_version="v1",
                    protocol_version="1.0",
                    time_zone="UTC",
                    preferences={},
                    consented_at=START,
                    starts_at=START,
                    ends_at=DEADLINE,
                )
            )
        assert client.get(path).status_code == 200
        assert client.post(EXPORT, json=selection).status_code == 409
        assert client.delete(f"/diary/{entry}").status_code == 204
        assert client.get(path).status_code == 404
        assert client.post(EXPORT, json=selection).status_code == 404
        with _session_factory()() as session:
            assert not DiaryRepository(session, owner).manifest_current(manifest)
