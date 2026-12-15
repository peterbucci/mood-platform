"""Prompt reconciliation with a disposable database and a controlled server clock."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest
from app.main import app
from owner_client import owner_client

SYNC = "/diary/prompts/sync"
REPORT = "/diary/prompts/report"
SCHEDULE = datetime(2026, 12, 15, 10, tzinfo=UTC)
CHECK = SCHEDULE - timedelta(minutes=30)
START = SCHEDULE + timedelta(minutes=1)
ANSWER = START + timedelta(seconds=10)


@pytest.fixture
def diary(monkeypatch: pytest.MonkeyPatch, migrated_diary_database: str):
    monkeypatch.setenv("OWNER_USER_ID", str(uuid4()))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", "synthetic")
    monkeypatch.setenv("PGTZ", "America/New_York")
    with owner_client(app) as client, patch("app.services.diary_service.datetime") as clock:
        clock.now.return_value = CHECK
        yield client, clock.now


def schedule(window: int = 1) -> dict:
    return {
        "prompt_id": str(uuid4()),
        "time_zone": "America/New_York",
        "scheduled_at": SCHEDULE.isoformat(),
        "questionnaire_version": "v1",
        "window": window,
    }


def submission(prompt_id: str) -> dict:
    return {
        "client_event_id": str(uuid4()),
        "source": "prompt",
        "prompt_id": prompt_id,
        "time_zone": "America/New_York",
        "observed_at": START.isoformat(),
        "answered_at": ANSWER.isoformat(),
        "questionnaire_version": "v1",
        "pleasantness": 3,
        "activation": 6,
        "energy": 1,
        "stress": 4,
        "note": "synthetic-private",
    }


def test_schedule_replay_late_sync_and_deletion_are_owner_scoped(
    diary, monkeypatch, migrated_diary_database
):
    client, clock = diary
    event = schedule()
    prompt = event["prompt_id"]
    device = str(uuid4())
    batch = {"device_time": CHECK.isoformat(), "device_id": device, "events": [event]}
    for _ in range(2):
        assert client.post(SYNC, json=batch).json() == {
            "server_time": "2026-12-15T09:30:00Z",
            "conflicts": [],
        }
    assert client.get(REPORT).json()["rows"][0]["status"] == "pending"

    clock.return_value = ANSWER + timedelta(seconds=1)
    response = submission(prompt)
    assert client.post("/diary", json=response | {"stress": None}).status_code == 422
    saved = client.post("/diary", json=response).json()
    assert client.post("/diary", json=response).json() == saved
    assert client.post("/diary", json=submission(prompt)).status_code == 409

    clock.return_value = SCHEDULE + timedelta(days=2)
    # Resyncing an old device sample must not move the original server comparison.
    delivery = SCHEDULE + timedelta(seconds=15)
    detail = event | {"delivered_at": delivery.isoformat(), "started_at": START.isoformat()}
    assert client.post(SYNC, json=batch | {"events": [detail]}).json()["conflicts"] == []
    assert client.post(SYNC, json=batch).json()["conflicts"] == []
    with psycopg.connect(migrated_diary_database) as conn:
        assert conn.execute("SELECT server_time FROM prompt_clock_checks").fetchall() == [(CHECK,)]
    report = client.get(REPORT)
    assert report.status_code == 200, report.text
    assert report.headers["cache-control"] == "no-store"
    assert "synthetic-private" not in report.text and device not in report.text
    assert "pleasantness" not in report.text
    (row,) = report.json()["rows"]
    assert row["prompt_id"] == prompt and row["status"] == "completed"
    assert row["timing_eligible"] and row["exclusions"] == []
    assert row["delivery_to_start_seconds"] == 45 and row["completion_seconds"] == 10
    assert row["started_at"] == saved["observed_at"]
    assert row["answered_at"] == saved["answered_at"]
    assert row["received_at"] == saved["received_at"]
    assert row["delivered_at"] == "2026-12-15T10:00:15Z"
    assert (
        client.patch(
            "/diary/" + saved["id"], json={"expected_revision": 1, "stress": 5}
        ).status_code
        == 200
    )
    assert client.get(REPORT).json()["rows"] == [row]

    with monkeypatch.context() as other:
        other.setenv("OWNER_USER_ID", str(uuid4()))
        assert client.get(REPORT).json()["rows"] == []
        assert client.post(SYNC, json=batch).status_code == 200
        assert client.get(REPORT).json()["rows"][0]["status"] == "expired"
        assert client.post(f"/diary/prompts/{prompt}/skip").status_code == 204
    assert client.get(REPORT).json()["rows"] == [row]

    assert client.delete("/diary/" + saved["id"]).status_code == 204
    assert client.post("/diary", json=submission(prompt)).status_code == 409
    assert client.post(f"/diary/prompts/{prompt}/skip").status_code == 409
    assert client.post(SYNC, json=batch | {"events": [detail]}).status_code == 200
    deleted = client.get(REPORT).json()
    assert deleted["windows"][0]["scheduled"] == 0
    assert deleted["rows"][0]["status"] == "deleted"
    for field in ("started_at", "answered_at", "received_at"):
        assert deleted["rows"][0][field] is None


def test_answer_before_schedule_preserves_late_entries_and_cannot_borrow_clock_evidence(diary):
    client, clock = diary
    prompt = schedule(window=2)
    assert (
        client.post(
            SYNC, json={"device_id": str(uuid4()), "device_time": CHECK.isoformat(), "events": []}
        ).status_code
        == 200
    )
    clock.return_value = ANSWER + timedelta(hours=25)
    response = submission(prompt["prompt_id"]) | {"clock_quality": "trusted"}
    saved = client.post("/diary", json=response).json()
    for source in ("personal", "retrospective"):
        assert (
            client.post(
                "/diary",
                json=response
                | {"source": source, "prompt_id": None, "client_event_id": str(uuid4())},
            ).status_code
            == 201
        )
    assert client.get(REPORT).json()["rows"] == []
    assert (
        client.post(
            SYNC,
            json={
                "device_id": str(uuid4()),
                "device_time": clock.return_value.isoformat(),
                "events": [prompt],
            },
        ).status_code
        == 200
    )
    report = client.get(REPORT).json()
    (row,) = report["rows"]
    assert row["status"] == "late" and row["started_at"] == saved["observed_at"]
    assert row["delivered_at"] is None and not row["timing_eligible"]
    assert set(row["exclusions"]) == {"late_receipt", "clock_unverified"}
    assert report["windows"][1]["completed"] == report["windows"][1]["late"] == 1
    assert client.get("/diary/" + saved["id"]).json() == saved


def test_partial_schedule_conflicts_and_missed_prompts_create_no_mood_entries(diary):
    client, clock = diary
    events = [schedule(), schedule(), schedule(2), schedule(3)]
    batch = {"device_id": str(uuid4()), "device_time": CHECK.isoformat(), "events": events[:1]}
    assert client.post(SYNC, json=batch).status_code == 200
    events[0]["window"] = 2
    events[1]["started_at"] = START.isoformat()
    events[3]["cancelled_at"] = CHECK.isoformat()
    clock.return_value = ANSWER + timedelta(minutes=30)
    batch["events"] = events
    for _ in range(2):
        assert client.post(SYNC, json=batch).json()["conflicts"] == [events[0]["prompt_id"]]
        assert client.post(f"/diary/prompts/{events[2]['prompt_id']}/skip").status_code == 204
    report = client.get(REPORT).json()
    first, second, third = report["windows"]
    assert first["missing"] == 2 and first["incomplete"] == first["expired"] == 1
    assert second["skipped"] == 1 and second["missing"] == 0
    assert third["cancelled"] == 1 and third["scheduled"] == 0
    assert len(report["rows"]) == 4
    assert all(row["answered_at"] is None for row in report["rows"])
    assert client.get("/diary").json() == []


def test_repeated_wall_minute_is_idempotent_only_for_the_same_instant(diary):
    client, _ = diary
    event = schedule() | {"scheduled_at": "2026-11-01T01:30:00-04:00"}
    batch = {"device_time": CHECK.isoformat(), "events": [event]}
    assert client.post(SYNC, json=batch).json()["conflicts"] == []
    event["scheduled_at"] = "2026-11-01T05:30:00Z"
    assert client.post(SYNC, json=batch).json()["conflicts"] == []
    event["scheduled_at"] = "2026-11-01T01:30:00-05:00"
    assert client.post(SYNC, json=batch).json()["conflicts"] == [event["prompt_id"]]
    (row,) = client.get(REPORT).json()["rows"]
    assert row["scheduled_at"] == "2026-11-01T05:30:00Z"


@pytest.mark.parametrize("prior_check", [False, True])
def test_restart_does_not_reset_first_choice_or_borrow_a_later_clock_check(diary, prior_check):
    client, clock = diary
    prompt = schedule()
    device = str(uuid4())
    if prior_check:
        batch = {"device_id": device, "device_time": CHECK.isoformat(), "events": []}
        assert client.post(SYNC, json=batch).status_code == 200

    # The app reconnects after the first choice. Its earlier start is queued offline.
    reconnect = START + timedelta(minutes=2)
    clock.return_value = reconnect
    batch = {"device_id": device, "device_time": reconnect.isoformat(), "events": [prompt]}
    assert client.post(SYNC, json=batch).status_code == 200
    restart = reconnect + timedelta(seconds=30)
    answer = restart + timedelta(seconds=10)
    clock.return_value = answer + timedelta(seconds=1)
    response = submission(prompt["prompt_id"]) | {
        "observed_at": restart.isoformat(),
        "answered_at": answer.isoformat(),
    }
    saved = client.post("/diary", json=response).json()
    (row,) = client.get(REPORT).json()["rows"]
    assert row["timing_eligible"] and row["completion_seconds"] == 10

    batch["events"] = [prompt | {"started_at": START.isoformat()}]
    batch["device_time"] = clock.return_value.isoformat()
    assert client.post(SYNC, json=batch).status_code == 200
    (row,) = client.get(REPORT).json()["rows"]
    assert row["started_at"] == "2026-12-15T10:01:00Z"
    assert row["status"] == "late" and row["completion_seconds"] == 160
    assert row["exclusions"] == (
        ["late_answer"] if prior_check else ["late_answer", "clock_unverified"]
    )
    assert row["received_at"] == saved["received_at"]
    assert client.get("/diary/" + saved["id"]).json() == saved
