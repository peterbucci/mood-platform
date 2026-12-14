from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors, sql
from sqlalchemy.exc import DBAPIError

BEFORE = "20260309_000018"
DIARY = "20261214_000019"
OBSERVED = datetime.fromisoformat("2026-11-01T01:30:00-04:00")
RECEIVED = OBSERVED + timedelta(seconds=29)


def test_legacy_round_trip_and_replay(diary_database: str, diary_alembic: Config) -> None:
    owner, event, sleep, label = (uuid.uuid4() for _ in range(4))
    with psycopg.connect(diary_database, autocommit=True) as conn:
        # Compare absolute instants across the repeated local hour during DST fallback.
        conn.execute("SET TIME ZONE 'UTC'")
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            """
            INSERT INTO sleep_features
                (id, user_id, captured_at, extractor_version, window_start, window_end,
                 source_timezone)
            VALUES (%s, %s, %s, 'original', %s, %s, 'America/New_York')
            """,
            (sleep, owner, OBSERVED, OBSERVED - timedelta(hours=6), OBSERVED),
        )
        original = (event, owner, OBSERVED, RECEIVED, "calm", "Original term", "sample", sleep)
        conn.execute(
            """
            INSERT INTO mood_entries
                (id, user_id, entry_at, created_at, label_category_key, label_emotion, note,
                 sleep_features_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            original,
        )
        conn.execute(
            """
            INSERT INTO features (id, "userId", "createdAt", source, data)
            VALUES ('feature', %s, 100, 'fixture', '{}')
            """,
            (str(owner),),
        )
        conn.execute(
            """
            INSERT INTO requests (id, "userId", "createdAt", status, "featureId", source)
            VALUES ('request', %s, 99, 'fulfilled', 'feature', 'fixture')
            """,
            (str(owner),),
        )
        historical = (label, str(owner), "feature", "request", "energized", "Happy", RECEIVED)
        conn.execute(
            """
            INSERT INTO labels
                (id, "userId", "featureId", "requestId", category, "emotionWord", "createdAt")
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            historical,
        )

        # The migration is in-place. Re-running it must never copy legacy labels into the diary.
        for revision in (DIARY, DIARY, BEFORE, DIARY):
            if revision == BEFORE:
                command.downgrade(diary_alembic, BEFORE)
            else:
                command.upgrade(diary_alembic, DIARY)
                assert conn.execute(
                    """
                    SELECT schema_version, questionnaire_version, time_zone, answered_at,
                           pleasantness, activation, energy, stress FROM mood_entries
                    """
                ).fetchall() == [(0, None, None, None, None, None, None, None)]
                with pytest.raises(errors.CheckViolation):
                    conn.execute("UPDATE mood_entries SET energy = 4")
            assert conn.execute(
                """
                SELECT id, user_id, entry_at, created_at, label_category_key, label_emotion,
                       note, sleep_features_id FROM mood_entries
                """
            ).fetchall() == [original]
            assert conn.execute(
                """
                SELECT id, "userId", "featureId", "requestId", category, "emotionWord", "createdAt"
                FROM labels
                """
            ).fetchall() == [historical]
            with pytest.raises(errors.ForeignKeyViolation):
                conn.execute("DELETE FROM sleep_features WHERE id = %s", (sleep,))


def _insert(conn: psycopg.Connection, owner: uuid.UUID, **changes: object) -> None:
    row = {
        "id": uuid.uuid4(),
        "user_id": owner,
        "client_event_id": uuid.uuid4(),
        "schema_version": 1,
        "questionnaire_version": "v1",
        "entry_at": OBSERVED,
        "answered_at": OBSERVED + timedelta(seconds=10),
        "created_at": RECEIVED,
        "time_zone": "America/New_York",
        "clock_quality": "unknown",
        "source": "personal",
        "energy": 4,
        "emotions": ["Happy", "Anxious"],
        **changes,
    }
    conn.execute(
        sql.SQL("INSERT INTO mood_entries ({}) VALUES ({})").format(
            sql.SQL(", ").join(map(sql.Identifier, row)),
            sql.SQL(", ").join(sql.Placeholder() for _ in row),
        ),
        tuple(row.values()),
    )


def test_database_enforces_diary_contract(diary_database: str, diary_alembic: Config) -> None:
    command.upgrade(diary_alembic, DIARY)
    owner, other, event, prompt = (uuid.uuid4() for _ in range(4))
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s), (%s)", (owner, other))
        _insert(conn, owner, client_event_id=event)
        assert conn.execute(
            "SELECT pleasantness, activation, energy, stress, emotions FROM mood_entries"
        ).fetchone() == (None, None, 4, None, ["Happy", "Anxious"])
        _insert(conn, other, client_event_id=event, source="retrospective")
        with pytest.raises(errors.UniqueViolation):
            _insert(conn, owner, client_event_id=event)
        complete = dict(source="prompt", prompt_id=prompt, pleasantness=1, activation=7, stress=1)
        _insert(conn, owner, **complete)
        with pytest.raises(errors.UniqueViolation):
            _insert(conn, owner, **complete)
        for invalid in (
            {"pleasantness": 0},
            {"activation": 8},
            {"energy": 0},
            {"stress": 8},
            {"questionnaire_version": None},
            {"questionnaire_version": "other"},
            {"schema_version": 2},
            {"time_zone": None},
            {"clock_quality": "invalid"},
            {"source": "prompt", "prompt_id": uuid.uuid4()},
            {**complete, "prompt_id": None},
            {"prompt_id": uuid.uuid4()},
            {"answered_at": OBSERVED - timedelta(seconds=1)},
            {"label_emotion": "Happy"},
            {"revision": 2},
        ):
            with pytest.raises(errors.CheckViolation):
                _insert(conn, owner, **invalid)
        with pytest.raises(errors.DatatypeMismatch):
            _insert(conn, owner, stress=True)
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, BEFORE)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (DIARY,)
        assert conn.execute("SELECT count(*) FROM mood_entries").fetchone() == (3,)


def test_downgrade_protects_non_entry_records(diary_database: str, diary_alembic: Config) -> None:
    command.upgrade(diary_alembic, DIARY)
    owner = uuid.uuid4()
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            "INSERT INTO prompt_skips (user_id, prompt_id) VALUES (%s, %s)",
            (owner, uuid.uuid4()),
        )
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, BEFORE)
        conn.execute("DELETE FROM prompt_skips")
        conn.execute(
            "INSERT INTO mood_deletions (user_id, entry_id, client_event_id) VALUES (%s, %s, %s)",
            (owner, uuid.uuid4(), uuid.uuid4()),
        )
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, BEFORE)
        assert conn.execute("SELECT count(*) FROM mood_deletions").fetchone() == (1,)
