"""Synthetic PostgreSQL checks for revision history and observation-time replay."""

from datetime import datetime, timedelta
from io import StringIO
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from app.db.models import User
from app.db.session import _session_factory
from app.repositories.wearable_repository import WearableRepository
from app.schemas.wearable import WearableQuery, WearableReading
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from sqlalchemy.exc import DBAPIError

PREVIOUS = "20261214_000022"
READINGS = "20261214_000023"


def test_offline_migration_guards_against_wearable_data_loss(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{PREVIOUS}:{READINGS}", sql=True)
    upgrade = diary_alembic.output_buffer.getvalue()
    assert "PRIMARY KEY (user_id, signal, source, record_id, revision)" in upgrade
    assert "CREATE INDEX ix_wearable_window" in upgrade
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{READINGS}:{PREVIOUS}", sql=True)
    downgrade = diary_alembic.output_buffer.getvalue()
    assert (
        downgrade.index("LOCK TABLE")
        < downgrade.index("Cannot downgrade")
        < downgrade.index("DROP TABLE")
    )


def test_upgrade_preserves_legacy_rows_and_downgrade_requires_empty_history(
    diary_database: str, diary_alembic: Config
) -> None:
    owner, entry = uuid4(), uuid4()
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            """
            INSERT INTO mood_entries (id, user_id, entry_at, label_category_key, label_emotion)
            VALUES (%s, %s, now(), 'calm', 'Original term')
            """,
            (entry, owner),
        )
        command.upgrade(diary_alembic, READINGS)
        assert conn.execute("SELECT count(*) FROM wearable_readings").fetchone() == (0,)
        command.downgrade(diary_alembic, PREVIOUS)
        command.upgrade(diary_alembic, READINGS)
        assert conn.execute(
            "SELECT id, label_category_key, questionnaire_version, energy FROM mood_entries"
        ).fetchall() == [(entry, "calm", None, None)]
        insert = """
            INSERT INTO wearable_readings
                (user_id, source, record_id, revision, signal, unit, value,
                 start_at, end_at, available_at, time_zone)
            VALUES (%s, 'watch', 'bucket', 1, 'steps', 'steps', 0,
                    '2026-01-15T09:59:00Z', '2026-01-15T10:00:00Z', %s, 'UTC')
        """
        receipt = datetime.fromisoformat("2026-01-15T10:00:00Z")
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(insert, (uuid4(), receipt))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(insert, (owner, receipt - timedelta(minutes=1)))
        conn.execute(insert, (owner, receipt))
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (READINGS,)
        assert conn.execute(
            "SELECT user_id, revision, value FROM wearable_readings"
        ).fetchall() == [(owner, 1, 0)]
        conn.execute("DELETE FROM users WHERE id = %s", (owner,))
        assert conn.execute("SELECT count(*) FROM wearable_readings").fetchone() == (0,)


def test_stored_replay_matches_fixture_across_late_sync_and_time_corrections(
    migrated_diary_database: str,
) -> None:
    owner, other = uuid4(), uuid4()
    cutoff = datetime.fromisoformat("2026-01-15T10:00:00-05:00")
    sync = cutoff + timedelta(minutes=2)
    start = cutoff - timedelta(minutes=30)
    original = WearableReading(
        subject_id=str(owner),
        signal="heart_rate",
        source="watch",
        record_id="a",
        revision=1,
        start_at=start,
        available_at=cutoff,
        time_zone="America/New_York",
        value=70,
        unit="bpm",
    )

    def sample(**changes) -> WearableReading:
        return WearableReading.model_validate({**original.model_dump(), **changes})

    late = sample(record_id="late", start_at=cutoff - timedelta(minutes=5), available_at=sync)
    rows = [
        original,
        late,
        sample(revision=2, start_at=cutoff, available_at=sync),
        sample(source="band", value=None, missing_reason="denied"),
        sample(signal="steps", unit="steps", value=0, end_at=cutoff),
        sample(
            signal="sleep",
            unit="minutes",
            value=400,
            is_main_sleep=True,
            start_at=cutoff - timedelta(hours=10),
            end_at=cutoff,
        ),
        sample(subject_id=str(other), value=120),
    ]
    replay = StaticFitbitPayloadClient(readings=rows)
    with _session_factory().begin() as session:
        session.add_all([User(id=owner), User(id=other)])
        session.flush()
        repo = WearableRepository(session, owner)
        for row in reversed(rows[:-1]):
            repo.add(row)
        WearableRepository(session, other).add(rows[-1])
        repo.add(sample(available_at=sync))
        repo.add(late.model_copy(update={"available_at": cutoff}))
        with pytest.raises(ValueError, match="Conflicting"):
            repo.add(sample(value=111))
        with pytest.raises(ValueError, match="subject"):
            repo.add(rows[-1])

    with _session_factory()() as session:
        repo = WearableRepository(session, owner)
        window = WearableQuery(
            subject_id=str(owner),
            signals={"steps", "sleep", "heart_rate"},
            start=start,
            end=cutoff,
            as_of=cutoff,
        )
        assert repo.read(window.model_copy(update={"subject_id": str(other)})) == ()
        for query in (
            window,
            window.model_copy(update={"signals": frozenset({"steps"})}),
            window.model_copy(update={"as_of": sync}),
            window.model_copy(update={"end": sync, "as_of": sync}),
        ):
            assert repo.read(query) == replay.read(query)
        assert repo.read(window) == replay.read(window)
