"""End-to-end diary checks. No provider, credentials for a watch or running worker."""

import secrets
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from app.db.session import _session_factory
from app.main import app
from app.repositories.diary_repository import DiaryRepository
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


def test_worker_stopped_and_late_completion(client, owner, migrated_diary_database):
    body = check_in(energy=None)
    saved = client.post("/diary", json=body)
    assert saved.status_code == 201, saved.text
    first = saved.json()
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
            (entry_id, datetime(2026, 7, 7, 14, tzinfo=UTC))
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
    for value in (0, 8, 1.2, False, "7"):
        assert client.post("/diary", json=check_in(stress=value)).status_code == 422
    new = client.post("/diary", json=check_in(source="retrospective")).json()
    assert new["eligibility"] == "retrospective"
    assert client.get("/diary?limit=1").json() == [new]
    legacy = client.get("/diary?offset=1").json()[0]
    assert legacy["id"] == old_id and legacy["eligibility"] == "legacy"
    assert legacy["label_emotion"] == "Quiet" and legacy["activation"] is None
    assert legacy["questionnaire_version"] is None and legacy["time_zone"] is None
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
            fitbit_client=None,
            user_batch_size=1,
            request_batch_size=5,
            lock_owner_id="fixture",
            lock_ttl_seconds=10,
            lock_prefix="fixture",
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
