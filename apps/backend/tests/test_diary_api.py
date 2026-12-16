"""End-to-end diary checks. No provider, credentials for a watch or running worker."""

import json
import secrets
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg
import pytest
from app import questionnaires
from app.db.session import _session_factory
from app.main import app
from app.repositories.diary_repository import DiaryRepository
from app.schemas.predictors import VERSION
from app.services.features.snapshot import build_snapshot
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from app.worker import process_pending_once
from fastapi.testclient import TestClient


@pytest.fixture
def owner(monkeypatch: pytest.MonkeyPatch, migrated_diary_database: str) -> UUID:
    user = uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(user))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", "test-extractor")
    return user


@pytest.fixture
def client(owner: UUID, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    key = secrets.token_urlsafe(32)
    monkeypatch.setenv("OWNER_API_KEY", key)
    with TestClient(app, headers={"Authorization": f"Bearer {key}"}) as authenticated:
        yield authenticated


def check_in(**changes):
    return {
        "client_event_id": str(uuid4()),
        "observed_at": "2026-07-07T10:00:00-04:00",
        "answered_at": "2026-07-07T14:00:09Z",
        "time_zone": "America/New_York",
        "source": "personal",
        "questionnaire_version": "v1",
        "energy": 1,
        "stress": 7,
        "activation": 4,
        "pleasantness": 5,
        "activity": "work",
        "social": "alone",
        "location": "home",
        "emotions": ["Excited", "Tired"],
        "note": "synthetic",
        **changes,
    }


def test_worker_stopped_and_late_completion(client, owner, migrated_diary_database, monkeypatch):
    monkeypatch.setenv("PGTZ", "America/New_York")
    body = check_in(energy=None)
    saved = client.post("/diary", json=body)
    assert saved.status_code == 201, saved.text
    first = saved.json()
    assert first["observed_at"] == "2026-07-07T14:00:00Z"
    assert first["time_zone"] == "America/New_York"
    assert first["energy"] is None and not first["complete"]
    assert first["eligibility"] == "incomplete" and first["clock_quality"] == "unknown"
    entry_id = UUID(first["id"])
    endpoint = f"/diary/{entry_id}"
    assert client.get(endpoint).json() == first
    assert client.post("/diary", json=body).json() == first
    assert client.post("/diary", json={**body, "note": "different"}).status_code == 409
    with _session_factory()() as session:
        worker = DiaryRepository(session, owner)
        assert worker.pending("test-extractor") == [
            (entry_id, datetime(2026, 7, 7, 14, tzinfo=UTC), False)
        ]
        assert worker.manifest_current({entry_id: 1})
        assert not DiaryRepository(session, uuid4()).fulfill(entry_id, "test-extractor", {})
        assert not worker.fulfill(entry_id, "wrong-version", {})
        assert worker.fulfill(entry_id, "test-extractor", {"steps": 0})
        assert not worker.fulfill(entry_id, "test-extractor", {"steps": 5})
        session.commit()

    update = {"expected_revision": 1, "energy": 7, "emotions": [], "note": None}
    edited = client.patch(endpoint, json=update).json()
    assert edited["revision"] == 2 and edited["revised_at"]
    assert client.get(endpoint).json() == edited
    assert edited["complete"] and edited["eligibility"] == "unevaluated"
    assert edited["note"] is None and edited["emotions"] == []
    for key in ("id", "observed_at", "answered_at", "received_at", "questionnaire_version"):
        assert first[key] == edited[key]
    assert client.patch(endpoint, json=update).status_code == 409
    assert (
        client.patch(endpoint, json={"expected_revision": 2, "observed_at": "x"}).status_code == 422
    )
    assert client.post("/diary", json=body).json() == edited
    with psycopg.connect(migrated_diary_database) as conn:
        assert conn.execute("select data from mood_revisions").fetchone()[0]["note"] == "synthetic"
        assert conn.execute("select data from mood_snapshots").fetchall() == [({"steps": 0},)]
    with _session_factory()() as session:
        repo = DiaryRepository(session, owner)
        assert not repo.manifest_current({entry_id: 1})
        assert repo.manifest_current({entry_id: 2})
    assert client.delete(endpoint).status_code == 204
    assert client.get(endpoint).status_code == 404
    assert client.post("/diary", json=body).status_code == 409
    assert client.get("/diary").json() == []
    with _session_factory()() as session:
        repo = DiaryRepository(session, owner)
        assert not repo.manifest_current({entry_id: 2})
        assert not repo.fulfill(entry_id, "test-extractor", {"steps": 2})
    with psycopg.connect(migrated_diary_database) as conn:
        assert conn.execute("select count(*) from mood_revisions").fetchone() == (0,)
        assert conn.execute("select count(*) from mood_snapshots").fetchone() == (0,)
        assert conn.execute("select entry_id from mood_deletions").fetchall() == [(entry_id,)]


def test_snapshot_is_private_and_stays_with_the_original_observation(
    client: TestClient, owner: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    monkeypatch.setenv("PGTZ", "America/New_York")
    latest = "/diary/snapshots/latest"
    assert client.get(latest, headers={"Authorization": ""}).status_code == 401
    assert client.get(latest).json() is None
    # The earlier observation arrives last and finishes processing first.
    second = client.post("/diary", json=check_in(observed_at="2026-07-07T14:00:01Z")).json()
    first = client.post("/diary", json=check_in()).json()
    entry_id = UUID(first["id"])
    path = f"/diary/{entry_id}/snapshot"
    assert client.get(path, headers={"Authorization": ""}).status_code == 401
    assert client.get(f"/diary/{uuid4()}/snapshot").status_code == 404
    assert client.get(path).json()["status"] == "pending"
    cutoff = datetime.fromisoformat(first["observed_at"])
    data = build_snapshot(
        StaticFitbitPayloadClient(readings=[]), subject_id=str(owner), observed_at=cutoff
    )
    with _session_factory()() as session:
        assert DiaryRepository(session, owner).fulfill(entry_id, VERSION, data)
        session.commit()

    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", "new-release")
    result = client.get(path).json()
    assert result["entry_id"] == first["id"]
    assert result["cutoff"] == first["observed_at"] != first["answered_at"]
    assert result["extractor_version"] == VERSION
    assert result["status"] == "missing"
    pending = client.get(f"/diary/{second['id']}/snapshot").json()
    assert pending["status"] == "pending" and pending["entry_id"] == second["id"]
    assert client.get(latest).json() == pending
    assert client.get("/diary").json() == [second, first]
    update = {"expected_revision": 1, "energy": 7, "note": "synthetic edit"}
    assert client.patch(f"/diary/{entry_id}", json=update).status_code == 200
    assert client.get(path).json() == result
    with monkeypatch.context() as other:
        other.setenv("OWNER_USER_ID", str(uuid4()))
        assert client.get(path).status_code == 404
        assert client.get(latest).json() is None
        foreign = client.post("/diary", json=check_in(observed_at="2026-07-07T14:00:02Z")).json()
        assert client.get(latest).json()["entry_id"] == foreign["id"]
    assert client.get(latest).json() == pending
    assert client.delete(f"/diary/{second['id']}").status_code == 204
    assert client.get(latest).json() == result
    assert client.delete(f"/diary/{entry_id}").status_code == 204
    assert client.get(path).status_code == 404
    assert client.get(latest).json() is None


def test_concurrent_first_write_and_owner_isolation(client, owner, monkeypatch):
    body = check_in()
    with ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(lambda _: client.post("/diary", json=body), range(5)))
    assert all(r.status_code == 201 for r in results)
    first = results[0].json()
    assert all(r.json() == first for r in results)
    with _session_factory()() as session:
        assert len(DiaryRepository(session, owner).pending("test-extractor")) == 1
    path = "/diary/" + first["id"]
    monkeypatch.setenv("OWNER_USER_ID", str(uuid4()))
    assert client.get("/diary").json() == []
    assert client.get(path).status_code == 404
    assert client.patch(path, json={"expected_revision": 1, "energy": 6}).status_code == 404
    assert client.delete(path).status_code == 404
    assert client.post("/diary", json=body).json()["id"] != first["id"]
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    assert client.get("/diary").json() == [first]


def test_owner_rotation_preserves_diary_and_rejects_previous_device(client, monkeypatch):
    saved = client.post("/diary", json=check_in()).json()
    path = "/diary/" + saved["id"]
    replacement = secrets.token_urlsafe(32)
    monkeypatch.setenv("OWNER_API_KEY", replacement)
    # The original client still presents its saved key. None of its writes should take effect.
    assert client.get(path).status_code == 401
    assert client.post("/diary", json=check_in()).status_code == 401
    assert client.patch(path, json={"expected_revision": 1, "stress": 1}).status_code == 401
    assert client.delete(path).status_code == 401
    client.headers["Authorization"] = f"Bearer {replacement}"
    assert client.get("/owner/session").status_code == 204
    assert client.get("/diary").json() == [saved]
    assert client.patch(path, json={"expected_revision": 1, "stress": 1}).json()["revision"] == 2
    assert client.delete(path).status_code == 204
    assert client.get("/diary").json() == []


def test_prompt_answers_skips_and_late_retries(client):
    prompt = str(uuid4())
    body = check_in(source="prompt", prompt_id=prompt)
    assert client.post("/diary", json={**body, "stress": None}).status_code == 422
    saved = client.post("/diary", json=body).json()
    assert saved["complete"] and saved["prompt_id"] == prompt
    path = "/diary/" + saved["id"]
    assert client.patch(path, json={"expected_revision": 1, "stress": None}).status_code == 422
    assert client.patch(path, json={"expected_revision": 1, "stress": 2}).json()["revision"] == 2
    assert client.post(f"/diary/prompts/{prompt}/skip").status_code == 409
    assert client.post("/diary", json={**body, "client_event_id": str(uuid4())}).status_code == 409
    skipped = str(uuid4())
    for _ in range(2):
        assert client.post(f"/diary/prompts/{skipped}/skip").status_code == 204
    assert (
        client.post("/diary", json=check_in(source="prompt", prompt_id=skipped)).status_code == 409
    )
    assert len(client.get("/diary").json()) == 1
    assert client.delete(path).status_code == 204
    assert client.post("/diary", json=body).status_code == 409


def test_chronological_history_legacy_and_invalid_input(client):
    old = {
        "entry_at": "2026-07-06T09:00:00Z",
        "label_category_key": "calm",
        "label_emotion": "Quiet",
    }
    old_id = client.post("/moods", json=old).json()["id"]
    assert client.get("/diary/snapshots/latest").json() is None
    for value in (0, 8, 1.2, False, "7"):
        assert client.post("/diary", json=check_in(stress=value)).status_code == 422
    new = client.post("/diary", json=check_in(source="retrospective")).json()
    assert new["eligibility"] == "retrospective"
    assert client.get("/diary?limit=1").json() == [new]
    legacy = client.get("/diary?offset=1").json()[0]
    assert legacy["id"] == old_id and legacy["eligibility"] == "legacy"
    assert legacy["label_emotion"] == "Quiet" and legacy["activation"] is None
    assert legacy["questionnaire_version"] is None and legacy["time_zone"] is None
    assert client.get(f"/diary/{old_id}/snapshot").json()["status"] == "unavailable"
    assert (
        client.patch(f"/diary/{old_id}", json={"expected_revision": 1, "energy": 4}).status_code
        == 409
    )
    assert client.delete("/diary/" + old_id).status_code == 204
    assert client.delete("/diary/" + new["id"]).status_code == 204


def test_worker_resumes_without_legacy_requests_and_handles_delete_during_extraction(
    client, owner, migrated_diary_database
):
    first = client.post("/diary", json=check_in()).json()
    deleted = client.post("/diary", json=check_in(observed_at="2026-07-07T14:00:01Z")).json()
    seen = []

    def synthetic_extract(user, cutoff):
        assert user == owner
        seen.append(cutoff)
        if cutoff.second == 1:
            # The owner deletes the entry after the job was read but before completion.
            assert client.delete("/diary/" + deleted["id"]).status_code == 204
        return {"steps": 42}

    def run_job(extractor=None):
        return process_pending_once(
            session_factory=_session_factory(),
            request_batch_size=5,
            diary_extractor=extractor,
        )

    assert run_job() == 0
    assert run_job(synthetic_extract) == 1
    assert run_job(synthetic_extract) == 0
    assert seen == [datetime(2026, 7, 7, 14, 0, s, tzinfo=UTC) for s in (0, 1)]
    assert client.get("/diary").json() == [first]
    with psycopg.connect(migrated_diary_database) as conn:
        assert conn.execute(
            "select entry_id, data, fulfilled_at is not null from mood_snapshots"
        ).fetchall() == [(UUID(first["id"]), {"steps": 42}, True)]


def activate_synthetic_release(monkeypatch, database):
    """Change wording, choices and completion rules without shipping a second instrument."""
    v1 = questionnaires.registry.resolve("v1")
    v2 = v1.model_dump(mode="json")
    v2.update(
        version="v2",
        effective_date="2026-12-15",
        reason="Synthetic coexistence test",
        personal_min_ratings=2,
        note_max_length=12,
    )
    v2["questions"][0]["question"] = "Synthetic question?"
    v2["questions"][0]["anchors"][0] = "Synthetic anchor"
    v2["contexts"][0]["options"] = ["commute", "rest"]
    v2["emotions"] = ["Excited", "Tired", "Synthetic"]
    registry = questionnaires.Registry.model_validate(
        {"current": "v2", "versions": [v1, v2], "pooling_rules": []}
    )
    with psycopg.connect(database) as conn:
        conn.execute(
            "INSERT INTO questionnaire_versions (version, definition_sha256) VALUES (%s, %s)",
            ("v2", registry.resolve("v2").sha256),
        )
    monkeypatch.setattr(questionnaires, "registry", registry)
    return registry


def test_offline_prompt_lost_acknowledgement_replays_once_after_upgrade(
    client: TestClient, migrated_diary_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft = check_in(
        source="prompt",
        prompt_id=str(uuid4()),
        observed_at="2026-12-14T22:15:00-05:00",
        answered_at="2026-12-15T03:15:09Z",
    )
    queued = json.dumps(draft)
    activate_synthetic_release(monkeypatch, migrated_diary_database)

    with patch("app.services.diary_service.datetime") as clock:
        clock.now.return_value = datetime(2026, 12, 15, 14, tzinfo=UTC)
        # The server commits, but the device loses the acknowledgement and restarts.
        assert client.post("/diary", json=json.loads(queued)).status_code == 201
        clock.now.return_value = datetime(2026, 12, 15, 15, tzinfo=UTC)
        saved = client.post("/diary", json=json.loads(queued)).json()
        assert client.post("/diary", json=json.loads(queued)).json() == saved

    assert {key: saved[key] for key in draft} == draft | {"observed_at": "2026-12-15T03:15:00Z"}
    assert saved["received_at"] == "2026-12-15T14:00:00Z"
    assert saved["revision"] == 1
    assert client.get("/diary").json() == [saved]
    with psycopg.connect(migrated_diary_database) as conn:
        assert conn.execute(
            "SELECT entry_id, extractor_version, fulfilled_at FROM mood_snapshots"
        ).fetchall() == [(UUID(saved["id"]), "test-extractor", None)]

    assert client.delete("/diary/" + saved["id"]).status_code == 204
    assert client.post("/diary", json=json.loads(queued)).status_code == 409
    assert client.get("/diary").json() == []
    with psycopg.connect(migrated_diary_database) as conn:
        assert conn.execute("SELECT count(*) FROM mood_snapshots").fetchone() == (0,)


def test_pending_draft_replay_and_corrections_use_original_release(
    client, migrated_diary_database, monkeypatch
):
    early = check_in(activity="rest")
    saved = client.post("/diary", json=early).json()
    pending = json.dumps(check_in(pleasantness=None, activation=None, energy=None, stress=None))
    activate_synthetic_release(monkeypatch, migrated_diary_database)
    assert client.get("/diary").json() == [saved]
    assert client.post("/diary", json=early).json() == saved
    assert client.post("/diary", json=early | {"questionnaire_version": "v2"}).status_code == 409
    assert client.post("/diary", json=check_in(questionnaire_version="v99")).status_code == 422

    draft = json.loads(pending)
    old = client.post("/diary", json=draft).json()
    assert old["questionnaire_version"] == "v1" and not old["complete"]
    assert old["client_event_id"] == draft["client_event_id"]
    endpoint = "/diary/" + old["id"]
    for change in (
        {"activity": "commute"},
        {"emotions": ["Synthetic"]},
        {"questionnaire_version": "v2", "energy": 5},
    ):
        assert client.patch(endpoint, json={"expected_revision": 1, **change}).status_code == 422
    edited = client.patch(
        endpoint, json={"expected_revision": 1, "energy": 4, "activity": "study"}
    ).json()
    assert edited["revision"] == 2 and edited["questionnaire_version"] == "v1"
    assert client.post("/diary", json=json.loads(pending)).json() == edited

    new = check_in(questionnaire_version="v2", activity="commute", stress=None, energy=None)
    for change in ({"activity": "work"}, {"activation": None}, {"note": "x" * 13}):
        assert client.post("/diary", json=new | change).status_code == 422
    current = client.post("/diary", json=new).json()
    endpoint = "/diary/" + current["id"]
    assert (
        client.patch(endpoint, json={"expected_revision": 1, "activation": None}).status_code == 422
    )
    corrected = client.patch(
        endpoint, json={"expected_revision": 1, "energy": 6, "stress": 5}
    ).json()
    assert corrected["complete"] and corrected["questionnaire_version"] == "v2"
    assert client.post("/diary", json=new).json() == corrected
    with psycopg.connect(migrated_diary_database) as conn:
        assert conn.execute(
            """SELECT e.questionnaire_version, r.data->>'activity'
               FROM mood_revisions r JOIN mood_entries e ON e.id = r.entry_id
               ORDER BY e.questionnaire_version"""
        ).fetchall() == [("v1", "work"), ("v2", "commute")]


def test_rating_export_preserves_labels_and_requires_exact_compatibility(
    client, migrated_diary_database, monkeypatch
):
    monkeypatch.setenv("PGTZ", "America/New_York")
    old = client.post("/diary", json=check_in(energy=None, note="excluded personal text")).json()
    registry = activate_synthetic_release(monkeypatch, migrated_diary_database)
    new = client.post(
        "/diary",
        json=check_in(
            questionnaire_version="v2", activity="commute", observed_at="2026-07-07T14:00:05Z"
        ),
    ).json()
    updated = client.patch("/diary/" + old["id"], json={"expected_revision": 1, "stress": 3})
    assert updated.status_code == 200
    route = "/diary/ratings/export"
    single = client.post(route, json={"entry_ids": [old["id"]]})
    assert single.status_code == 200
    v1 = registry.resolve("v1")
    assert single.json() == {
        "questionnaires": [{"definition": v1.model_dump(mode="json"), "sha256": v1.sha256}],
        "pooling_rule": None,
        "rows": [
            {
                "entry_id": old["id"],
                "revision": 2,
                "questionnaire_version": "v1",
                "observed_at": "2026-07-07T14:00:00Z",
                "pleasantness": 5,
                "activation": 4,
                "energy": None,
                "stress": 3,
            }
        ],
    }
    selection = {"entry_ids": [new["id"], old["id"]]}
    assert client.post(route, json=selection).status_code == 409
    rule = {"versions": ["v1", "v2"], "reason": "Synthetic approval for this test only."}
    approved = questionnaires.Registry.model_validate(
        registry.model_dump() | {"pooling_rules": [rule]}
    )
    monkeypatch.setattr(questionnaires, "registry", approved)
    export = client.post(route, json=selection).json()
    assert export["pooling_rule"] == rule
    assert [row["questionnaire_version"] for row in export["rows"]] == ["v1", "v2"]
    assert export["rows"][0] == single.json()["rows"][0]
    assert export["questionnaires"][1]["definition"] == registry.resolve("v2").model_dump(
        mode="json"
    )


def test_rating_export_is_private_and_rejects_legacy_or_missing_rows(client, owner, monkeypatch):
    route = "/diary/ratings/export"
    saved = client.post("/diary", json=check_in()).json()["id"]
    selection = {"entry_ids": [saved]}
    assert client.post(route, json=selection, headers={"Authorization": ""}).status_code == 401
    assert client.post(route, json=selection | {"user_id": str(owner)}).status_code == 422
    for ids in ([], [saved, saved], [str(uuid4()) for _ in range(101)]):
        assert client.post(route, json={"entry_ids": ids}).status_code == 422
    legacy = client.post(
        "/moods",
        json={
            "entry_at": "2026-07-06T09:00:00Z",
            "label_category_key": "calm",
            "label_emotion": "Quiet",
        },
    ).json()
    assert client.post(route, json={"entry_ids": [legacy["id"], saved]}).status_code == 409
    monkeypatch.setenv("OWNER_USER_ID", str(uuid4()))
    assert client.post(route, json=selection).status_code == 404
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    assert client.delete("/diary/" + saved).status_code == 204
    assert client.post(route, json=selection).status_code == 404


def test_mismatched_definition_cannot_reinterpret_saved_or_incoming_answers(client, monkeypatch):
    saved = client.post("/diary", json=check_in()).json()
    endpoint = "/diary/" + saved["id"]
    config = questionnaires.registry.model_dump(mode="json")
    config["versions"][0]["questions"][0]["anchors"][0] = "Unexpected edit"
    with monkeypatch.context() as patch:
        patch.setattr(questionnaires, "registry", questionnaires.Registry.model_validate(config))
        assert client.get(endpoint).status_code == 503
        assert client.post("/diary", json=check_in()).status_code == 503
        assert client.patch(endpoint, json={"expected_revision": 1, "energy": 6}).status_code == 503
        assert (
            client.post("/diary/ratings/export", json={"entry_ids": [saved["id"]]}).status_code
            == 503
        )
    assert client.get("/diary").json() == [saved]
