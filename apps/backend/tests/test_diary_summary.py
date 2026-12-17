"""Calendar ranges, privacy and query cost of the owner's diary summary."""

import platform
from datetime import UTC, date, datetime, timedelta
from statistics import median, quantiles
from time import perf_counter_ns
from unittest.mock import Mock
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from app import questionnaires
from app.db.models import MoodEntry, MoodSnapshot, QuestionnaireVersion, User
from app.db.session import _session_factory
from app.dependencies import get_diary_service
from app.main import app
from app.repositories.diary_repository import DiaryRepository
from app.services.diary_service import DiaryService
from fastapi.testclient import TestClient
from owner_client import owner_client
from sqlalchemy import event

PATH = "/diary/summary"
ZONE = ZoneInfo("America/New_York")
END = date(2026, 3, 12)
PARAMS = {"end_date": END.isoformat(), "days": 30, "time_zone": ZONE.key}
DAY = timedelta(days=1)
TICK = timedelta(microseconds=1)


def test_summary_requires_owner_and_valid_calendar_request(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/summary_test")
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    repo = Mock(spec_set=DiaryRepository)
    service = DiaryService(repo, "test")
    monkeypatch.setitem(app.dependency_overrides, get_diary_service, lambda: service)
    with owner_client(app) as client:
        assert client.get(PATH, params=PARAMS, headers={"Authorization": ""}).status_code == 401
        for field in PARAMS:
            params = {k: v for k, v in PARAMS.items() if k != field}
            assert client.get(PATH, params=params).status_code == 422
        for change in (
            {"days": 0},
            {"days": 8},
            {"days": 31},
            {"end_date": "2026-02-29"},
            {"end_date": "0001-01-01"},
            {"end_date": "9999-12-31"},
            {"time_zone": "Invalid/Zone"},
        ):
            assert client.get(PATH, params=PARAMS | change).status_code == 422
        repo.summary_rows.assert_not_called()
        repo.summary_rows.return_value = []
        empty = client.get(PATH, params=PARAMS)
        assert empty.status_code == 200 and empty.headers["cache-control"] == "no-store"
        assert empty.json() == {
            "start_date": "2026-02-11",
            "end_date": END.isoformat(),
            "time_zone": ZONE.key,
            "rows": [],
        }


def entry(owner: UUID, instant: datetime) -> MoodEntry:
    # Capture zone, server receipt and requested viewing zone intentionally differ.
    return MoodEntry(
        id=uuid4(),
        user_id=owner,
        entry_at=instant,
        answered_at=instant + timedelta(seconds=10),
        created_at=instant + DAY,
        time_zone="Asia/Taipei",
        schema_version=1,
        revision=1,
        questionnaire_version="v1",
        source="personal",
        client_event_id=uuid4(),
        clock_quality="unknown",
        energy=3,
        note="synthetic private detail",
        emotions=["Tired"],
    )


def check_range(client: TestClient, entries: list[MoodEntry], end: date, days: int) -> None:
    # Reference by local calendar membership, independent of the SQL interval bounds.
    start = end - (days - 1) * DAY
    expected = sorted(
        (e for e in entries if start <= e.entry_at.astimezone(ZONE).date() <= end),
        key=lambda e: (e.entry_at, e.id),
    )
    response = client.get(PATH, params=PARAMS | {"end_date": end.isoformat(), "days": days})
    assert response.status_code == 200
    body = response.json()
    rows = body.pop("rows")
    assert body == {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "time_zone": ZONE.key,
    }
    assert len(rows) == len(expected)
    for row, item in zip(rows, expected, strict=True):
        assert row == {
            "id": str(item.id),
            "observed_at": item.entry_at.isoformat().replace("+00:00", "Z"),
            "local_date": item.entry_at.astimezone(ZONE).date().isoformat(),
            "schema_version": item.schema_version,
            "questionnaire_version": item.questionnaire_version,
            "revision": item.revision,
            "source": item.source or "legacy",
            "label_category_key": item.label_category_key,
            "label_emotion": item.label_emotion,
            **{key: getattr(item, key) for key in questionnaires.DIMENSIONS},
        }


def benchmark(client: TestClient) -> tuple[int, int, float, float]:
    """Warm the pool and query once. Measure HTTP through JSON serialization, excluding decoding."""
    with _session_factory()() as session:
        engine = session.get_bind()
    warm = client.get(PATH, params=PARAMS)
    assert warm.status_code == 200
    statements = []
    samples = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.lower())

    event.listen(engine, "before_cursor_execute", record)
    try:
        for _ in range(25):
            statements.clear()
            start = perf_counter_ns()
            response = client.get(PATH, params=PARAMS)
            samples.append((perf_counter_ns() - start) / 1e6)
            assert response.status_code == 200
            assert len(statements) == 1
            assert "mood_entries" in statements[0]
            for field in ("mood_snapshots", "mood_completions", "requests", ".note", ".emotions"):
                assert field not in statements[0]
    finally:
        event.remove(engine, "before_cursor_execute", record)
    p95 = quantiles(samples, n=20, method="inclusive")[-1]
    return len(warm.json()["rows"]), len(statements), round(median(samples), 3), round(p95, 3)


def test_summary_is_complete_and_one_query_at_both_sizes(
    migrated_diary_database, monkeypatch, capsys
):
    owner, other = uuid4(), uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    monkeypatch.setenv("PGTZ", "Pacific/Auckland")
    factory = _session_factory()
    end = datetime(2026, 3, 13, 4, tzinfo=UTC)  # Midnight after the spring-forward week.
    edited = entry(owner, end - timedelta(minutes=2))
    edited.created_at = end + timedelta(minutes=1)
    legacy = MoodEntry(
        id=uuid4(),
        user_id=owner,
        entry_at=end - DAY,
        schema_version=0,
        revision=1,
        label_category_key="calm",
        label_emotion="Quiet",
    )
    entries = [edited, legacy, entry(owner, end - DAY)]
    with factory.begin() as session:
        session.add_all([User(id=owner), User(id=other)])
        session.flush()
        session.add_all([*entries, entry(other, end - DAY)])
        session.flush()
        session.add(
            MoodSnapshot(
                entry_id=edited.id,
                extractor_version="test",
                fulfilled_at=end + timedelta(minutes=5),
                data={"synthetic-sensor": 1},
            )
        )
        postgres = ".".join(map(str, session.get_bind().dialect.server_version_info))

    with owner_client(app) as client:
        response = client.patch(f"/diary/{edited.id}", json={"expected_revision": 1, "energy": 7})
        assert response.status_code == 200
        edited.energy, edited.revision = 7, 2
        check_range(client, entries, END, 30)
        small = benchmark(client)

        # 110 entries at one instant exercise tie-breaking and the former 100-row cap.
        dense = [entry(owner, end - DAY) for _ in range(110)]
        for i in range(30):
            for j in range(5):
                dense.append(entry(owner, end - i * DAY - timedelta(hours=3 + j)))
        for days in (7, 14, 30):
            start = datetime.combine(END - (days - 1) * DAY, datetime.min.time(), ZONE)
            boundary = start.astimezone(UTC)
            dense.extend([entry(owner, boundary - TICK), entry(owner, boundary)])
        dense.extend([entry(owner, end - TICK), entry(owner, end)])
        dense[0].source = "retrospective"
        dense[1].source, dense[1].prompt_id = "prompt", uuid4()
        dense[1].pleasantness, dense[1].activation, dense[1].stress = 6, 2, 5
        with factory.begin() as session:
            session.add_all(dense)
        entries.extend(dense)
        for days in (7, 14, 30):
            check_range(client, entries, END, days)
        large = benchmark(client)
        assert small[0] == 3 and large[0] > 100
        assert small[1] == large[1] == 1
        with capsys.disabled():
            print(
                f"\nDIARY_SUMMARY_BENCH os={platform.system()} arch={platform.machine()} "
                f"python={platform.python_version()} postgres={postgres} "
                "days=30 runs=25 units=ms columns=rows,sql,p50,p95 "
                f"small={small} large={large}"
            )


def test_fall_back_preserves_both_one_thirties_and_original_versions(
    migrated_diary_database, monkeypatch
):
    owner = uuid4()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("WEARABLE_MODE", "diary")
    v1 = questionnaires.registry.resolve("v1")
    v2 = v1.model_copy(update={"version": "v2", "reason": "Synthetic instrument"})
    registry = questionnaires.Registry(current="v2", versions=(v1, v2), pooling_rules=())
    start = datetime(2026, 10, 26, 4, tzinfo=UTC)
    end = datetime(2026, 11, 2, 5, tzinfo=UTC)
    first = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    instants = [start - TICK, start, first, first + timedelta(hours=1), end - TICK, end]
    entries = [entry(owner, instant) for instant in instants]
    entries[3].questionnaire_version = "v2"
    with _session_factory().begin() as session:
        session.add(User(id=owner))
        session.add(QuestionnaireVersion(version="v2", definition_sha256=v2.sha256))
        session.flush()
        session.add_all(entries)
    with owner_client(app) as client:
        params = PARAMS | {"end_date": "2026-11-01", "days": 7}
        assert client.get(PATH, params=params).status_code == 503
        monkeypatch.setattr(questionnaires, "registry", registry)
        check_range(client, entries, date(2026, 11, 1), 7)
