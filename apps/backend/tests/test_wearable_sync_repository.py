"""Synthetic revision history, owner isolation, durable checkpoints and rollback."""

from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import Mock
from uuid import UUID, uuid4

import psycopg
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from app.db.models import User, WearableRevision
from app.db.session import _session_factory
from app.repositories.wearable_repository import WearableRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.wearable import WearableQuery, WearableReading
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

PREVIOUS = "20261216_000024"
SYNC = "20261216_000025"
END = datetime.fromisoformat("2026-12-14T16:00:00Z")
MINUTE = timedelta(minutes=1)


def _sample(owner: UUID) -> WearableReading:
    return WearableReading(
        subject_id=str(owner),
        source="synthetic",
        record_id="bucket",
        signal="steps",
        revision=1,
        start_at=END - MINUTE,
        end_at=END,
        available_at=END,
        time_zone="UTC",
        value=0,
        unit="steps",
    )


def test_offline_migration_locks_and_guards_both_tables(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{PREVIOUS}:{SYNC}", sql=True)
    sql = diary_alembic.output_buffer.getvalue()
    assert "ALTER TABLE google_health_connections ADD COLUMN grant_id UUID" in sql
    assert "PRIMARY KEY (user_id, signal)" in sql
    assert "REFERENCES users (id) ON DELETE CASCADE" in sql
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{SYNC}:{PREVIOUS}", sql=True)
    sql = diary_alembic.output_buffer.getvalue()
    assert sql.index("LOCK TABLE") < sql.index("Cannot downgrade") < sql.index("DROP TABLE")
    assert sql.index("Cannot downgrade") < sql.index("DROP COLUMN grant_id")


def test_upgrade_preserves_existing_grant_and_refuses_lossy_downgrade(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, PREVIOUS)
    owner = uuid4()
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            """
            INSERT INTO google_health_connections
                (user_id, status, granted, access_encrypted, refresh_encrypted, expires_at)
            VALUES (%s, 'connected', ARRAY['steps'], 'a', 'b', now())
            """,
            (owner,),
        )
        command.upgrade(diary_alembic, SYNC)
        assert conn.execute(
            "SELECT grant_id, granted FROM google_health_connections"
        ).fetchall() == [(None, ["steps"])]
        assert conn.execute("SELECT count(*) FROM wearable_sync_states").fetchone() == (0,)
        command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute(
            "SELECT user_id, access_encrypted, refresh_encrypted FROM google_health_connections"
        ).fetchall() == [(owner, "a", "b")]
        command.upgrade(diary_alembic, SYNC)
        conn.execute("UPDATE google_health_connections SET grant_id = %s", (uuid4(),))
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        conn.execute("UPDATE google_health_connections SET grant_id = NULL")
        insert = """
            INSERT INTO wearable_sync_states (user_id, signal, status, last_attempt_at)
            VALUES (%s, %s, %s, now())
        """
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(insert, (uuid4(), "steps", "error"))
        for invalid in [("other", "error"), ("steps", "unknown"), ("steps", "ok")]:
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(insert, (owner, *invalid))
        conn.execute(insert, (owner, "steps", "denied"))
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (SYNC,)
        assert conn.execute("SELECT status FROM wearable_sync_states").fetchall() == [("denied",)]
        conn.execute("DELETE FROM users WHERE id = %s", (owner,))
        assert conn.execute("SELECT count(*) FROM wearable_sync_states").fetchone() == (0,)
        command.downgrade(diary_alembic, PREVIOUS)


def test_bad_batches_fail_before_persisting_readings_or_checkpoints() -> None:
    session = Mock(spec=Session)
    session.get.return_value = None
    owner = uuid4()
    repo = WearableSyncRepository(session, owner)
    row = _sample(owner)
    for batch in [
        (row, _sample(uuid4())),
        (row, row.model_copy(update={"value": 20})),
        (row.model_copy(update={"signal": "heart_rate", "unit": "bpm"}),),
    ]:
        with pytest.raises(ValueError):
            repo.save("steps", batch, through=END, received_at=END)
    with pytest.raises(ValueError):
        repo.save("steps", (row,), through=END - MINUTE, received_at=END)
    with pytest.raises(ValueError):
        repo.fail("steps", "raw message", attempted_at=END)
    session.execute.assert_not_called()
    session.add.assert_not_called()


def test_overlaps_revisions_and_availability_match_replay(migrated_diary_database: str) -> None:
    owner, other = uuid4(), uuid4()
    row = _sample(owner)
    first, retry, correction = END + MINUTE, END + 2 * MINUTE, END + 3 * MINUTE
    changed = row.model_copy(
        update={"value": 5, "start_at": END - 2 * MINUTE, "end_at": END - MINUTE}
    )
    with _session_factory().begin() as session:
        session.add_all([User(id=owner), User(id=other)])
        session.flush()
        repo = WearableSyncRepository(session, owner)
        repo.save("steps", (row, row), through=END, received_at=first)
        state = repo.get("steps")
        assert state and state.status == "ok" and state.latest_reading_at == END
        assert WearableSyncRepository(session, other).get("steps") is None
        assert repo.get("heart_rate") is None
        repo.save("steps", (row,), through=first, received_at=retry)
        repo.save("steps", (changed,), through=retry, received_at=correction)
        repo.save("steps", (changed,), through=correction, received_at=correction + MINUTE)
        assert state.latest_reading_at == END - MINUTE
        assert session.scalar(sa.select(sa.func.count()).select_from(WearableRevision)) == 2

    replay = StaticFitbitPayloadClient(
        readings=[
            row.model_copy(update={"available_at": first}),
            changed.model_copy(update={"revision": 2, "available_at": correction}),
        ]
    )
    with _session_factory()() as session:
        for cutoff in (END, first, retry, correction):
            window = WearableQuery(
                subject_id=str(owner),
                signals={"steps"},
                start=END - 3 * MINUTE,
                end=END,
                as_of=cutoff,
            )
            assert WearableRepository(session, owner).read(window) == replay.read(window)


def test_failure_or_interruption_preserves_checkpoint_and_coverage(
    migrated_diary_database: str,
) -> None:
    owner = uuid4()
    row = _sample(owner)
    later = END + MINUTE
    with _session_factory().begin() as session:
        session.add(User(id=owner))
        session.flush()
        repo = WearableSyncRepository(session, owner)
        repo.save("steps", (row,), through=END, received_at=END)
    with pytest.raises(RuntimeError, match="interrupted"), _session_factory().begin() as session:
        WearableSyncRepository(session, owner).save(
            "steps", (row.model_copy(update={"value": 12}),), through=later, received_at=later
        )
        raise RuntimeError("interrupted")
    with _session_factory().begin() as session:
        repo = WearableSyncRepository(session, owner)
        assert session.scalar(sa.select(sa.func.count()).select_from(WearableRevision)) == 1
        for reason in ("error", "denied", "unsupported"):
            repo.fail("steps", reason, attempted_at=later)
            state = repo.get("steps")
            assert state and state.status == reason and state.last_attempt_at == later
            assert state.through == state.last_success_at == state.latest_reading_at == END
        with pytest.raises(ValueError, match="backwards"):
            repo.save("steps", (), through=END - MINUTE, received_at=later)
        repo.save("steps", (), through=later, received_at=later)
        assert state.status == "absent" and state.through == state.last_success_at == later
        assert state.latest_reading_at == END
