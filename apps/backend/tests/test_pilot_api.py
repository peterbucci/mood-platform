"""Owner-only feasibility enrollment, lifecycle and separation from ordinary exports."""

import os
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from app import questionnaires
from app.db.session import _session_factory
from app.main import app
from app.repositories.diary_repository import DiaryRepository
from owner_client import owner_client

CURRENT = "/diary/pilot/current"
START = "/diary/pilot/start"
RATINGS = "/diary/ratings/export"
ZONE = "America/New_York"
# Consent at 23:30 on Oct 31. The next local day includes the autumn clock change.
CONSENT = datetime(2026, 11, 1, 3, 30, tzinfo=UTC)
FIRST = datetime(2026, 11, 1, 14, tzinfo=UTC)  # 09:00 local
END = datetime(2026, 11, 15, 5, tzinfo=UTC)
SCORES = {"pleasantness": 3, "activation": 6, "energy": 1, "stress": 4}


@pytest.fixture
def pilot(monkeypatch, migrated_diary_database):
    monkeypatch.setenv("OWNER_USER_ID", str(uuid4()))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", "synthetic")
    plan = {
        "consent": True,
        "device_id": str(uuid4()),
        "time_zone": ZONE,
        "questionnaire_version": "v1",
        "preferences": {
            "enabled": True,
            "seed": str(uuid4()),
            "quietStart": "22:00",
            "quietEnd": "07:00",
            "windows": [
                {"enabled": True, "start": f"{h:02}:00", "end": f"{h + 3}:00"} for h in (8, 12, 17)
            ],
        },
    }
    events = [
        {
            "prompt_id": str(uuid4()),
            "time_zone": ZONE,
            "questionnaire_version": "v1",
            "window": window,
            "scheduled_at": (FIRST + timedelta(hours=hours)).isoformat(),
        }
        for window, hours in enumerate((0, 4, 9), start=1)
    ]
    batch = {"device_id": plan["device_id"], "device_time": CONSENT.isoformat(), "events": events}
    with (
        owner_client(app) as client,
        patch("app.services.diary_service.datetime", wraps=datetime) as dt,
    ):
        dt.now.return_value = CONSENT
        yield client, dt.now, plan, batch


def enroll(pilot) -> str:
    client, _, plan, batch = pilot
    assert client.post("/diary/prompts/sync", json=batch).json()["conflicts"] == []
    response = client.post(START, json=plan)
    assert response.status_code == 200
    return "/diary/pilot/" + response.json()["id"]


def entry(at: datetime, **changes) -> dict:
    return {
        "client_event_id": str(uuid4()),
        "time_zone": ZONE,
        "questionnaire_version": "v1",
        "source": "personal",
        "observed_at": at.isoformat(),
        "answered_at": (at + timedelta(seconds=12)).isoformat(),
        "note": "synthetic-private",
        **SCORES,
        **changes,
    }


def test_enrollment_requires_consent_and_synced_windows_and_uses_local_days(pilot, monkeypatch):
    client, clock, plan, batch = pilot
    assert client.get(CURRENT).json() is None
    assert client.post(START, json=plan).status_code == 409
    partial = batch | {"events": batch["events"][:2]}
    assert client.post("/diary/prompts/sync", json=partial).status_code == 200
    assert client.post(START, json=plan).status_code == 409
    assert client.post("/diary/prompts/sync", json=batch).status_code == 200
    assert client.post(START, json=plan | {"consent": False}).status_code == 422
    assert client.post(START, json=plan | {"device_id": str(uuid4())}).status_code == 409
    assert client.get(CURRENT).json() is None

    path = enroll(pilot)
    current = client.get(CURRENT).json()
    assert current["first_day"] == "2026-11-01" and current["last_day"] == "2026-11-14"
    assert current["status"] == "scheduled" and current["elapsed_days"] == 0
    assert client.post(START, json=plan).json() == current
    changed = plan | {"preferences": plan["preferences"] | {"seed": str(uuid4())}}
    assert client.post(START, json=changed).status_code == 409
    assert client.get(path + "/export").json()["rows"] == []
    with monkeypatch.context() as other:
        other.setenv("OWNER_USER_ID", str(uuid4()))
        assert client.get(CURRENT).json() is None
        assert client.get(path + "/export").status_code == 404
        assert client.post(path + "/stop").status_code == 404

    clock.return_value = END - timedelta(seconds=1)
    active = client.get(CURRENT).json()
    assert active["status"] == "active" and active["elapsed_days"] == 13
    clock.return_value = END
    final = client.get(CURRENT).json()
    assert final["status"] == "finished" and final["elapsed_days"] == 14


def test_pilot_export_uses_only_due_prompts_and_original_ratings(pilot):
    client, clock, plan, batch = pilot
    path = enroll(pilot) + "/export"
    first, second, third = batch["events"]
    other = first | {"prompt_id": str(uuid4())}
    extra = batch | {"device_id": str(uuid4()), "events": [other]}
    assert client.post("/diary/prompts/sync", json=extra).status_code == 200
    clock.return_value = FIRST + timedelta(minutes=2)
    response = entry(FIRST + timedelta(minutes=1), source="prompt", prompt_id=first["prompt_id"])
    saved = client.post("/diary", json=response).json()
    endpoint = "/diary/" + saved["id"]
    assert client.patch(endpoint, json={"expected_revision": 1, "energy": 7}).status_code == 200
    assert client.get(endpoint).json()["energy"] == 7
    for source in ("personal", "retrospective"):
        assert client.post("/diary", json=entry(FIRST, source=source)).status_code == 201

    result = client.get(path)
    assert result.headers["cache-control"] == "no-store"
    for key in (
        plan["device_id"],
        plan["preferences"]["seed"],
        first["prompt_id"],
        saved["id"],
        response["note"],
        "2026-11-01",
    ):
        assert key not in result.text
    report = result.json()
    assert report["format"] == "measurement-pilot-v1" and report["protocol_version"] == "1.0"
    assert report["questionnaire_sha256"] == questionnaires.registry.resolve("v1").sha256
    (row,) = report["rows"]
    assert row == {
        "day": 1,
        "window": 1,
        "status": "completed",
        "delivered": False,
        "timely": True,
        "time_to_start_seconds": 60,
        "delivery_to_start_seconds": None,
        "completion_seconds": 12,
        "ratings": SCORES,
    }

    clock.return_value = FIRST + timedelta(hours=10)
    assert client.post("/diary/prompts/" + second["prompt_id"] + "/skip").status_code == 204
    assert client.delete(endpoint).status_code == 204
    rows = client.get(path).json()["rows"]
    assert [(r["window"], r["status"], r["ratings"]) for r in rows] == [
        (2, "skipped", None),
        (3, "expired", None),
    ]
    cancelled = third | {"cancelled_at": CONSENT.isoformat()}
    assert (
        client.post("/diary/prompts/sync", json=batch | {"events": [cancelled]}).status_code == 200
    )
    assert [r["window"] for r in client.get(path).json()["rows"]] == [2]


def test_withdrawal_blocks_pilot_export_without_releasing_pilot_entries(pilot):
    client, clock, _, _ = pilot
    path = enroll(pilot)
    clock.return_value = FIRST + timedelta(minutes=2)
    partial = client.post("/diary", json=entry(FIRST, energy=None)).json()
    selection = {"entry_ids": [partial["id"]]}
    assert client.post(RATINGS, json=selection).status_code == 409
    with _session_factory()() as session:
        repo = DiaryRepository(session, UUID(os.environ["OWNER_USER_ID"]))
        assert not repo.manifest_current({UUID(partial["id"]): 1})
    for _ in range(2):
        assert client.post(path + "/stop").json()["status"] == "stopped"
    assert client.get(path + "/export").status_code == 409
    assert client.post(RATINGS, json=selection).status_code == 409
    assert client.get("/diary/" + partial["id"]).json() == partial


def test_late_prompt_stays_excluded_after_pilot_end_and_replay(pilot):
    client, clock, _, batch = pilot
    path = enroll(pilot)
    clock.return_value = END + timedelta(minutes=1)
    event = batch["events"][0] | {
        "prompt_id": str(uuid4()),
        "scheduled_at": (FIRST + timedelta(days=13)).isoformat(),
    }
    # The answer arrives before the device's final day of scheduling metadata.
    response = entry(END, source="prompt", prompt_id=event["prompt_id"])
    late = client.post("/diary", json=response).json()
    assert client.post("/diary", json=response).json() == late
    assert client.post(RATINGS, json={"entry_ids": [late["id"]]}).status_code == 409
    replay = batch | {"device_time": clock.return_value.isoformat(), "events": [event]}
    assert client.post("/diary/prompts/sync", json=replay).json()["conflicts"] == []
    exported = client.get(path + "/export").json()
    (last,) = [r for r in exported["rows"] if r["day"] == 14]
    assert last["status"] == "late" and not last["timely"] and last["ratings"] == SCORES
    ordinary = client.post("/diary", json=entry(END)).json()
    selection = {"entry_ids": [ordinary["id"]]}
    assert client.post(RATINGS, json=selection).status_code == 200
    selection["entry_ids"].append(late["id"])
    assert client.post(RATINGS, json=selection).status_code == 409
