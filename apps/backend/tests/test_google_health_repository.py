"""Synthetic Google Health storage, isolation, and migration checks."""

from io import StringIO
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from app.db.models import GoogleHealthConnection
from app.db.session import _session_factory
from app.repositories.google_health_repository import GoogleHealthRepository
from sqlalchemy.exc import DBAPIError

PREVIOUS = "20261214_000023"
CONNECTIONS = "20261216_000024"


def test_connection_repr_does_not_include_credentials_or_pending_state() -> None:
    row = GoogleHealthConnection(
        access_encrypted="synthetic-access",
        refresh_encrypted="synthetic-refresh",
        state_digest="synthetic-state",
        verifier_encrypted="synthetic-verifier",
    )
    assert "synthetic-" not in repr(row)


def test_offline_upgrade_and_downgrade_guard(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{PREVIOUS}:{CONNECTIONS}", sql=True)
    upgrade = diary_alembic.output_buffer.getvalue()
    assert "CREATE TABLE google_health_connections" in upgrade
    assert "PRIMARY KEY (user_id)" in upgrade
    assert "REFERENCES users (id) ON DELETE CASCADE" in upgrade
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{CONNECTIONS}:{PREVIOUS}", sql=True)
    downgrade = diary_alembic.output_buffer.getvalue()
    assert (
        downgrade.index("LOCK TABLE")
        < downgrade.index("Cannot downgrade")
        < downgrade.index("DROP TABLE")
    )


def test_upgrade_keeps_legacy_credentials_separate_and_guards_downgrade(
    diary_database: str, diary_alembic: Config
) -> None:
    owner = uuid4()
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            """
            INSERT INTO fitbit_tokens (user_id, access_token, refresh_token, scope, expires_at)
            VALUES (%s, 'legacy-a', 'legacy-b', 'activity', now())
            """,
            (owner,),
        )
        command.upgrade(diary_alembic, CONNECTIONS)
        assert conn.execute("SELECT count(*) FROM google_health_connections").fetchone() == (0,)
        command.downgrade(diary_alembic, PREVIOUS)
        command.upgrade(diary_alembic, CONNECTIONS)
        insert = "INSERT INTO google_health_connections (user_id) VALUES (%s)"
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(insert, (uuid4(),))
        conn.execute(insert, (owner,))
        for invalid in (
            "status = 'unknown'",
            "status = 'connected'",
            "access_encrypted = 'a'",
            "granted = ARRAY['steps']",
            "state_digest = 'digest'",
            "verifier_encrypted = 'v', state_expires_at = now()",
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(f"UPDATE google_health_connections SET {invalid}")
        conn.execute(
            """
            UPDATE google_health_connections SET status = 'connected', granted = ARRAY['sleep'],
                access_encrypted = 'a', refresh_encrypted = 'b', expires_at = now()
            """
        )
        for invalid in (
            "refresh_encrypted = NULL",
            "expires_at = NULL",
            "granted = '{}'",
            "granted = ARRAY['unsupported']",
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(f"UPDATE google_health_connections SET {invalid}")
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        conn.execute(
            """
            UPDATE google_health_connections SET
                state_digest = 'digest', verifier_encrypted = 'v', state_expires_at = now()
            """
        )
        conn.execute(
            """
            UPDATE google_health_connections SET status = 'disconnected', granted = '{}',
                access_encrypted = NULL, refresh_encrypted = NULL, expires_at = NULL
            """
        )
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (CONNECTIONS,)
        conn.execute(
            """
            UPDATE google_health_connections SET
                state_digest = NULL, verifier_encrypted = NULL, state_expires_at = NULL
            """
        )
        command.downgrade(diary_alembic, PREVIOUS)
        assert conn.execute(
            "SELECT user_id, access_token, refresh_token FROM fitbit_tokens"
        ).fetchall() == [(owner, "legacy-a", "legacy-b")]


def test_owner_lock_refreshes_cached_state_and_rolls_back_errors(
    migrated_diary_database: str,
) -> None:
    owner, other = uuid4(), uuid4()
    with _session_factory()() as session, _session_factory()() as worker:
        repo = GoogleHealthRepository(session, owner)
        assert not repo.is_demo()
        assert repo.get() is None
        with repo.locked(create=True) as first:
            assert first and first.status == "disconnected" and first.granted == []
        with GoogleHealthRepository(worker, owner).locked() as current:
            assert current
            current.status = "denied"
        with pytest.raises(RuntimeError, match="interrupted"):
            with repo.locked() as refreshed:
                assert refreshed is first and refreshed.status == "denied"
                with psycopg.connect(migrated_diary_database, autocommit=True) as conn:
                    with pytest.raises(psycopg.errors.LockNotAvailable):
                        conn.execute(
                            "SELECT user_id FROM google_health_connections FOR UPDATE NOWAIT"
                        )
                refreshed.status = "disconnected"
                raise RuntimeError("interrupted")
        saved = repo.get()
        assert saved is not None and saved.status == "denied"
        assert GoogleHealthRepository(worker, other).get() is None
