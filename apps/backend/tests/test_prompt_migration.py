"""Exercise the reminder migration independently of the current API."""

from datetime import datetime
from io import StringIO
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from sqlalchemy.exc import DBAPIError

REGISTRY = "20261214_000020"
PROMPTS = "20261214_000021"


def test_offline_prompt_downgrade_checks_for_loss_before_changing_tables(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{REGISTRY}:{PROMPTS}", sql=True)
    upgrade = diary_alembic.output_buffer.getvalue()
    assert "CREATE TABLE diary_prompts" in upgrade
    assert "PRIMARY KEY (user_id, device_id, device_time)" in upgrade
    assert "UNIQUE (user_id, prompt_id)" in upgrade
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{PROMPTS}:{REGISTRY}", sql=True)
    downgrade = diary_alembic.output_buffer.getvalue()
    assert (
        downgrade.index("LOCK TABLE")
        < downgrade.index("Cannot downgrade")
        < downgrade.index("DROP")
    )


def test_migration_does_not_infer_schedules_for_previous_entries_skips_or_deletions(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, REGISTRY)
    owner, event, prompt, skipped, deleted = (uuid4() for _ in range(5))
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            """
            INSERT INTO mood_entries
                (id, user_id, client_event_id, schema_version, questionnaire_version, source,
                 prompt_id, entry_at, answered_at, time_zone, clock_quality,
                 pleasantness, activation, energy, stress)
            VALUES (%s, %s, %s, 1, 'v1', 'prompt', %s, now(), now(), 'UTC', 'unknown', 1, 2, 4, 7)
            """,
            (event, owner, uuid4(), prompt),
        )
        conn.execute(
            "INSERT INTO prompt_skips (user_id, prompt_id) VALUES (%s,%s)", (owner, skipped)
        )
        conn.execute(
            "INSERT INTO mood_deletions (user_id, client_event_id, entry_id) VALUES (%s,%s,%s)",
            (owner, uuid4(), deleted),
        )
        for version in (PROMPTS, REGISTRY, PROMPTS):
            if version == PROMPTS:
                command.upgrade(diary_alembic, PROMPTS)
                assert conn.execute("SELECT * FROM diary_prompts").fetchall() == []
                assert conn.execute("SELECT * FROM prompt_clock_checks").fetchall() == []
                assert conn.execute("SELECT prompt_id FROM mood_deletions").fetchall() == [(None,)]
            else:
                command.downgrade(diary_alembic, REGISTRY)
            assert conn.execute(
                "SELECT id, prompt_id, questionnaire_version, energy FROM mood_entries"
            ).fetchall() == [(event, prompt, "v1", 4)]
            assert conn.execute("SELECT prompt_id FROM prompt_skips").fetchall() == [(skipped,)]
            assert conn.execute("SELECT entry_id FROM mood_deletions").fetchall() == [(deleted,)]


def test_prompt_identity_clock_scope_and_downgrade_guards(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, PROMPTS)
    first, second, prompt, device = (uuid4() for _ in range(4))
    scheduled = datetime.fromisoformat("2026-11-01T01:30:00-04:00")
    insert_prompt = """
        INSERT INTO diary_prompts
            (user_id, prompt_id, window_number, scheduled_at, time_zone, questionnaire_version)
        VALUES (%s, %s, %s, %s, 'America/New_York', %s)
    """
    insert_clock = """
        INSERT INTO prompt_clock_checks (user_id, device_id, device_time, server_time)
        VALUES (%s, %s, %s, now())
    """
    insert_deleted = """
        INSERT INTO mood_deletions (user_id, client_event_id, entry_id, prompt_id)
        VALUES (%s, %s, %s, %s)
    """
    with psycopg.connect(diary_database, autocommit=True) as conn:

        def check_guard() -> None:
            with pytest.raises(DBAPIError, match="Cannot downgrade"):
                command.downgrade(diary_alembic, REGISTRY)
            assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (PROMPTS,)

        conn.execute("INSERT INTO users (id) VALUES (%s), (%s)", (first, second))
        with pytest.raises(errors.CheckViolation):
            conn.execute(insert_prompt, (first, prompt, 4, scheduled, "v1"))
        with pytest.raises(errors.ForeignKeyViolation):
            conn.execute(insert_prompt, (first, prompt, 1, scheduled, "unknown"))
        for owner in (first, second):
            conn.execute(insert_prompt, (owner, prompt, 1, scheduled, "v1"))
        with pytest.raises(errors.UniqueViolation):
            conn.execute(insert_prompt, (first, prompt, 2, scheduled, "v1"))
        check_guard()
        assert (
            conn.execute(
                "SELECT scheduled_at, delivered_at, started_at FROM diary_prompts"
            ).fetchall()
            == [(scheduled, None, None)] * 2
        )
        conn.execute("DELETE FROM diary_prompts")

        conn.execute(insert_clock, (first, device, scheduled))
        conn.execute(insert_clock, (first, uuid4(), scheduled))
        with pytest.raises(errors.UniqueViolation):
            conn.execute(insert_clock, (first, device, scheduled))
        check_guard()
        conn.execute("DELETE FROM users WHERE id = %s", (first,))
        assert conn.execute("SELECT * FROM prompt_clock_checks").fetchall() == []

        conn.execute(insert_deleted, (second, uuid4(), uuid4(), prompt))
        with pytest.raises(errors.UniqueViolation):
            conn.execute(insert_deleted, (second, uuid4(), uuid4(), prompt))
        check_guard()
