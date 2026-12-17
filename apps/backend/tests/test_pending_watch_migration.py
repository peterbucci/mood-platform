"""Check that enabling delayed watch reads cannot opt existing entries into new imports."""

from datetime import datetime, timedelta
from io import StringIO
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from sqlalchemy.exc import DBAPIError

PREVIOUS = "20261217_000026"
PENDING = "20261217_000027"
START = datetime.fromisoformat("2026-12-14T10:00:00Z")
DEADLINE = START + timedelta(hours=24)


def test_offline_pending_watch_schema_and_rollback_order(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{PREVIOUS}:{PENDING}", sql=True)
    upgrade = diary_alembic.output_buffer.getvalue()
    assert "ADD COLUMN request_signals TEXT[]" in upgrade
    assert "ADD COLUMN preview JSONB" in upgrade
    assert "ADD COLUMN preview_due BOOLEAN DEFAULT false NOT NULL" in upgrade
    assert "ADD COLUMN retry_after TIMESTAMP WITH TIME ZONE" in upgrade
    assert "UPDATE mood_completions" not in upgrade
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{PENDING}:{PREVIOUS}", sql=True)
    rollback = diary_alembic.output_buffer.getvalue()
    lock = "LOCK TABLE wearable_sync_states, mood_completions IN ACCESS EXCLUSIVE MODE"
    assert rollback.index(lock) < rollback.index("Cannot downgrade") < rollback.index("DROP")


def seed(conn: psycopg.Connection) -> UUID:
    owner, entry = uuid4(), uuid4()
    conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
    conn.execute(
        """
        INSERT INTO mood_entries
            (id, user_id, client_event_id, schema_version, questionnaire_version,
             entry_at, answered_at, time_zone, clock_quality, source, stress)
        VALUES (%s, %s, %s, 1, 'v1', %s, %s, 'UTC', 'trusted', 'personal', 3)
        """,
        (entry, owner, uuid4(), START, START + timedelta(seconds=25)),
    )
    conn.execute(
        "INSERT INTO mood_snapshots (entry_id, extractor_version) VALUES (%s, 'diary-window-v3')",
        (entry,),
    )
    conn.execute(
        """
        INSERT INTO mood_completions
            (entry_id, extractor_version, completion_version, availability_cutoff,
             grant_id, granted)
        VALUES (%s, 'diary-window-v3', 'diary-completed-v1', %s, %s, ARRAY['steps', 'heart_rate'])
        """,
        (entry, DEADLINE, uuid4()),
    )
    conn.execute(
        """
        INSERT INTO wearable_sync_states (user_id, signal, status, last_attempt_at)
        VALUES (%s, 'steps', 'error', %s)
        """,
        (owner, START),
    )
    return entry


def test_existing_jobs_keep_their_grants_and_are_not_requeued(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, PREVIOUS)
    with psycopg.connect(diary_database, autocommit=True) as conn:
        seed(conn)
        previous = "SELECT entry_id, grant_id, granted, availability_cutoff FROM mood_completions"
        initial = conn.execute(previous).fetchall()
        for _ in range(2):
            command.upgrade(diary_alembic, PENDING)
            assert conn.execute(previous).fetchall() == initial
            assert conn.execute(
                "SELECT request_signals, preview, preview_due FROM mood_completions"
            ).fetchall() == [(None, None, False)]
            assert conn.execute(
                "SELECT last_attempt_at, retry_after FROM wearable_sync_states"
            ).fetchall() == [(START, None)]
            command.downgrade(diary_alembic, PREVIOUS)
            assert conn.execute(previous).fetchall() == initial


def test_pending_work_is_grant_scoped_and_cannot_outlive_finalization_or_deletion(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, PENDING)
    with psycopg.connect(diary_database, autocommit=True) as conn:
        entry = seed(conn)
        request = "UPDATE mood_completions SET request_signals = %s"
        for signals in [["sleep"], ["steps", "steps"], [None], [["steps"]]]:
            with pytest.raises(errors.CheckViolation):
                conn.execute(request, (signals,))
        with pytest.raises(errors.CheckViolation):
            conn.execute("UPDATE mood_completions SET preview_due = true")
        with pytest.raises(errors.CheckViolation):
            conn.execute("UPDATE mood_completions SET preview = '{}'")

        conn.execute(request, (["heart_rate", "steps"],))
        with pytest.raises(errors.CheckViolation):
            conn.execute("UPDATE mood_completions SET preview = '[]'")
        finish = "UPDATE mood_completions SET finalized_at = availability_cutoff, data = '{}'"
        with pytest.raises(errors.CheckViolation):
            conn.execute(finish)
        conn.execute(request, ([],))
        conn.execute("UPDATE mood_completions SET preview_due = true, preview = '{}'")
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute(
            "SELECT request_signals, preview, preview_due FROM mood_completions"
        ).fetchone() == ([], {}, True)
        with pytest.raises(errors.CheckViolation):
            conn.execute(finish)
        conn.execute(finish + ", preview_due = false, preview = NULL")
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        conn.execute("DELETE FROM mood_entries WHERE id = %s", (entry,))
        assert conn.execute("SELECT count(*) FROM mood_completions").fetchone() == (0,)

        pause = START + timedelta(hours=1)
        conn.execute("UPDATE wearable_sync_states SET retry_after = %s", (pause,))
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (PENDING,)
        assert conn.execute("SELECT retry_after FROM wearable_sync_states").fetchone() == (pause,)
        conn.execute("UPDATE wearable_sync_states SET retry_after = NULL")
        command.downgrade(diary_alembic, PREVIOUS)
