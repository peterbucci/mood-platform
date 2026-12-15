"""Check pilot enrollment without using personal observations or device settings."""

from datetime import datetime, timedelta
from io import StringIO
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from psycopg.types.json import Jsonb
from sqlalchemy.exc import DBAPIError

PROMPTS = "20261214_000021"
PILOTS = "20261214_000022"


def test_offline_migration_checks_for_pilot_history_before_dropping(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{PROMPTS}:{PILOTS}", sql=True)
    upgrade = diary_alembic.output_buffer.getvalue()
    assert "CREATE TABLE measurement_pilots" in upgrade
    assert "ON measurement_pilots (user_id, starts_at)" in upgrade
    assert "preferences JSONB NOT NULL" in upgrade
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{PILOTS}:{PROMPTS}", sql=True)
    downgrade = diary_alembic.output_buffer.getvalue()
    assert (
        downgrade.index("LOCK TABLE")
        < downgrade.index("Cannot downgrade")
        < downgrade.index("DROP TABLE")
    )


def test_prior_diary_and_schedules_do_not_enroll_anyone(
    diary_database: str, diary_alembic: Config
) -> None:
    owner, entry, prompt = (uuid4() for _ in range(3))
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            """
            INSERT INTO mood_entries (id, user_id, entry_at, label_category_key, label_emotion)
            VALUES (%s, %s, now(), 'calm', 'Original term')
            """,
            (entry, owner),
        )
        command.upgrade(diary_alembic, PROMPTS)
        conn.execute(
            """
            INSERT INTO diary_prompts
                (user_id, prompt_id, window_number, scheduled_at, time_zone, questionnaire_version)
            VALUES (%s, %s, 1, now(), 'UTC', 'v1')
            """,
            (owner, prompt),
        )
        for revision in (PILOTS, PILOTS, PROMPTS, PILOTS):
            if revision == PROMPTS:
                command.downgrade(diary_alembic, PROMPTS)
            else:
                command.upgrade(diary_alembic, PILOTS)
                assert conn.execute("SELECT id FROM measurement_pilots").fetchall() == []
            assert conn.execute(
                "SELECT id, label_category_key, questionnaire_version, activation FROM mood_entries"
            ).fetchall() == [(entry, "calm", None, None)]
            assert conn.execute(
                "SELECT prompt_id, questionnaire_version FROM diary_prompts"
            ).fetchall() == [(prompt, "v1")]


def test_fresh_pilot_validates_consent_and_preserves_stopped_periods(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, PILOTS)
    pilot, owner, device = (uuid4() for _ in range(3))
    start = datetime.fromisoformat("2026-10-25T00:00:00-04:00")
    end = datetime.fromisoformat("2026-11-08T00:00:00-05:00")
    consent = start - timedelta(hours=2)
    preferences = {"seed": "synthetic", "windows": [{"start": "08:00", "end": "10:00"}]}
    insert = """
        INSERT INTO measurement_pilots
            (id, user_id, device_id, questionnaire_version, protocol_version, time_zone,
             preferences, consented_at, starts_at, ends_at)
        VALUES (%s, %s, %s, %s, 'fixture', 'America/New_York', %s, %s, %s, %s)
    """
    fields = (pilot, owner, device, "v1", Jsonb(preferences), consent, start, end)
    with psycopg.connect(diary_database, autocommit=True) as conn:
        with pytest.raises(errors.ForeignKeyViolation):
            conn.execute(insert, fields)
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        with pytest.raises(errors.ForeignKeyViolation):
            conn.execute(insert, (*fields[:3], "unknown", *fields[4:]))
        with pytest.raises(errors.CheckViolation):
            conn.execute(insert, (*fields[:4], Jsonb([]), *fields[5:]))
        with pytest.raises(errors.CheckViolation):
            conn.execute(insert, (*fields[:5], end, start, end))
        with pytest.raises(errors.CheckViolation):
            conn.execute(insert, (*fields[:7], start))
        conn.execute(insert, fields)
        with pytest.raises(errors.UniqueViolation):
            conn.execute(insert, fields)
        with pytest.raises(errors.CheckViolation):
            conn.execute("UPDATE measurement_pilots SET stopped_at = %s", (consent - timedelta(1),))
        # Withdrawal may happen before the first scheduled day.
        conn.execute("UPDATE measurement_pilots SET stopped_at = consented_at")
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PROMPTS)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (PILOTS,)
        assert conn.execute(
            """
            SELECT id, questionnaire_version, preferences, starts_at, ends_at, stopped_at
            FROM measurement_pilots
            """
        ).fetchall() == [(pilot, "v1", preferences, start, end, consent)]
        conn.execute("DELETE FROM users WHERE id = %s", (owner,))
        assert conn.execute("SELECT id FROM measurement_pilots").fetchall() == []
