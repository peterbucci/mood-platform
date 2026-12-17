"""Protect both historical real-time snapshots and new follow-up jobs across upgrades."""

from datetime import datetime, timedelta
from io import StringIO
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from sqlalchemy.exc import DBAPIError

PREVIOUS = "20261216_000025"
COMPLETIONS = "20261217_000026"
START = datetime.fromisoformat("2026-12-14T10:00:00Z")
DEADLINE = START + timedelta(hours=24)


def test_offline_migration_preserves_version_binding_and_guards_downgrade(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{PREVIOUS}:{COMPLETIONS}", sql=True)
    upgrade = diary_alembic.output_buffer.getvalue()
    assert "PRIMARY KEY (entry_id, extractor_version, completion_version)" in upgrade
    assert "REFERENCES mood_snapshots (entry_id, extractor_version) ON DELETE CASCADE" in upgrade
    assert "ON mood_completions (availability_cutoff) WHERE finalized_at IS NULL" in upgrade
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{COMPLETIONS}:{PREVIOUS}", sql=True)
    sql = diary_alembic.output_buffer.getvalue()
    assert sql.index("LOCK TABLE") < sql.index("Cannot downgrade") < sql.index("DROP TABLE")


def _entry(conn: psycopg.Connection) -> UUID:
    entry, owner = uuid4(), uuid4()
    conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
    conn.execute(
        """
        INSERT INTO mood_entries
            (id, user_id, client_event_id, schema_version, questionnaire_version,
             entry_at, answered_at, time_zone, clock_quality, source, energy)
        VALUES (%s, %s, %s, 1, 'v1', %s, %s, 'UTC', 'trusted', 'personal', 4)
        """,
        (entry, owner, uuid4(), START, START + timedelta(seconds=10)),
    )
    return entry


def test_upgrade_does_not_relabel_or_backfill_prior_snapshots(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, PREVIOUS)
    with psycopg.connect(diary_database, autocommit=True) as conn:
        entry = _entry(conn)
        conn.execute(
            """
            INSERT INTO mood_snapshots (entry_id, extractor_version, fulfilled_at, data)
            VALUES (%s, 'diary-window-v2', NULL, NULL),
                   (%s, 'diary-window-v3', %s, '{"predictors": {}, "analysis_eligible": false}')
            """,
            (entry, entry, START + timedelta(minutes=1)),
        )
        history = "SELECT * FROM mood_snapshots ORDER BY extractor_version"
        original = conn.execute(history).fetchall()
        for target in (COMPLETIONS, COMPLETIONS, PREVIOUS, COMPLETIONS):
            if target == PREVIOUS:
                command.downgrade(diary_alembic, PREVIOUS)
            else:
                command.upgrade(diary_alembic, COMPLETIONS)
                assert conn.execute("SELECT count(*) FROM mood_completions").fetchone() == (0,)
            assert conn.execute(history).fetchall() == original


def test_fresh_upgrade_guards_pending_and_finalized_jobs_and_cascades_deletion(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, COMPLETIONS)
    with psycopg.connect(diary_database, autocommit=True) as conn:
        entry = _entry(conn)
        conn.execute(
            "INSERT INTO mood_snapshots (entry_id, extractor_version) VALUES (%s, 'v3')",
            (entry,),
        )
        insert = """
            INSERT INTO mood_completions
                (entry_id, extractor_version, completion_version, availability_cutoff, granted)
            VALUES (%s, %s, %s, %s, %s)
        """
        with pytest.raises(errors.ForeignKeyViolation):
            conn.execute(insert, (entry, "wrong", "c1", DEADLINE, []))
        with pytest.raises(errors.CheckViolation):
            conn.execute(insert, (entry, "v3", "c1", DEADLINE, ["other"]))
        pending = (entry, "v3", "c1", DEADLINE, ["steps"])
        conn.execute(insert, pending)
        with pytest.raises(errors.UniqueViolation):
            conn.execute(insert, pending)
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute(
            "SELECT availability_cutoff, granted, data, finalized_at FROM mood_completions"
        ).fetchall() == [(DEADLINE, ["steps"], None, None)]
        with pytest.raises(errors.CheckViolation):
            conn.execute("UPDATE mood_completions SET finalized_at = availability_cutoff")
        with pytest.raises(errors.CheckViolation):
            conn.execute("UPDATE mood_completions SET data = '{}'")
        finish = "UPDATE mood_completions SET finalized_at = %s, data = '{}'"
        with pytest.raises(errors.CheckViolation):
            conn.execute(finish, (DEADLINE - timedelta(microseconds=1),))
        conn.execute(finish, (DEADLINE,))
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (COMPLETIONS,)
        assert conn.execute("SELECT finalized_at, data FROM mood_completions").fetchone() == (
            DEADLINE,
            {},
        )
        conn.execute(insert, (entry, "v3", "c2", DEADLINE, []))
        conn.execute("DELETE FROM mood_entries WHERE id = %s", (entry,))
        assert conn.execute("SELECT count(*) FROM mood_completions").fetchone() == (0,)
        command.downgrade(diary_alembic, PREVIOUS)
