"""Verify instrument identity independently of the API and the active mobile release."""

import hashlib
import json
from io import StringIO
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import errors
from sqlalchemy.exc import DBAPIError

DIARY = "20261214_000019"
REGISTRY = "20261214_000020"


def test_offline_migration_pins_the_original_v1_and_guards_downgrade(
    diary_alembic: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/offline_only")
    path = Path(__file__).resolve().parents[1] / "app/questionnaires/registry.json"
    releases = json.loads(path.read_text(encoding="utf-8"))["versions"]
    v1 = next(item for item in releases if item["version"] == "v1")
    canonical = json.dumps(v1, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    diary_alembic.output_buffer = StringIO()
    command.upgrade(diary_alembic, f"{DIARY}:{REGISTRY}", sql=True)
    assert f"VALUES ('v1', '{digest}')" in diary_alembic.output_buffer.getvalue()
    diary_alembic.output_buffer = StringIO()
    command.downgrade(diary_alembic, f"{REGISTRY}:{DIARY}", sql=True)
    script = diary_alembic.output_buffer.getvalue()
    assert script.index("Cannot downgrade") < script.index("DROP TABLE questionnaire_versions")


def _insert_entry(conn: psycopg.Connection, owner: UUID, version: str | None) -> UUID:
    entry_id = uuid4()
    conn.execute(
        """
        INSERT INTO mood_entries
            (id, user_id, client_event_id, schema_version, questionnaire_version,
             entry_at, answered_at, time_zone, clock_quality, source, energy)
        VALUES (%s, %s, %s, 1, %s, now(), now(), 'UTC', 'unknown', 'personal', 4)
        """,
        (entry_id, owner, uuid4(), version),
    )
    return entry_id


def test_registry_round_trip_preserves_v1_revisions_and_unscored_history(
    diary_database: str, diary_alembic: Config
) -> None:
    owner, legacy = uuid4(), uuid4()
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        conn.execute(
            """
            INSERT INTO mood_entries (id, user_id, entry_at, label_category_key, label_emotion)
            VALUES (%s, %s, now(), 'calm', 'Relaxed')
            """,
            (legacy, owner),
        )
        command.upgrade(diary_alembic, DIARY)
        entry = _insert_entry(conn, owner, "v1")
        conn.execute(
            """
            INSERT INTO mood_revisions (entry_id, revision, data, replaced_at)
            VALUES (%s, 1, '{"energy": 4}', now())
            """,
            (entry,),
        )
        conn.execute(
            "UPDATE mood_entries SET energy = 5, revision = 2, revised_at = now() WHERE id = %s",
            (entry,),
        )
        for target in (REGISTRY, DIARY, REGISTRY):
            if target == DIARY:
                command.downgrade(diary_alembic, DIARY)
                with pytest.raises(errors.CheckViolation):
                    _insert_entry(conn, owner, "v2")
            else:
                command.upgrade(diary_alembic, REGISTRY)
                assert conn.execute("SELECT version FROM questionnaire_versions").fetchall() == [
                    ("v1",)
                ]
                with pytest.raises(errors.CheckViolation):
                    conn.execute("UPDATE mood_entries SET energy = 4 WHERE id = %s", (legacy,))
            rows = conn.execute(
                """
                SELECT e.id, e.questionnaire_version, e.label_category_key, e.label_emotion,
                       e.pleasantness, e.activation, e.energy, e.stress, e.revision, r.data
                FROM mood_entries e LEFT JOIN mood_revisions r ON r.entry_id = e.id
                ORDER BY e.schema_version
                """
            ).fetchall()
            assert rows == [
                (legacy, None, "calm", "Relaxed", None, None, None, None, 1, None),
                (entry, "v1", None, None, None, None, 5, None, 2, {"energy": 4}),
            ]


def test_registry_is_append_only_and_existing_bindings_are_immutable(
    diary_database: str, diary_alembic: Config
) -> None:
    command.upgrade(diary_alembic, REGISTRY)
    owner = uuid4()
    with psycopg.connect(diary_database, autocommit=True) as conn:
        conn.execute("INSERT INTO users (id) VALUES (%s)", (owner,))
        with pytest.raises(errors.CheckViolation):
            _insert_entry(conn, owner, None)
        with pytest.raises(errors.ForeignKeyViolation):
            _insert_entry(conn, owner, "v2")
        with pytest.raises(errors.CheckViolation):
            conn.execute("INSERT INTO questionnaire_versions VALUES ('v2', 'invalid')")
        conn.execute("INSERT INTO questionnaire_versions VALUES ('v2', %s)", ("a" * 64,))
        for sql in (
            "UPDATE questionnaire_versions SET definition_sha256 = repeat('b', 64)",
            "DELETE FROM questionnaire_versions WHERE version = 'v2'",
            "TRUNCATE questionnaire_versions CASCADE",
        ):
            with pytest.raises(errors.CheckViolation, match="immutable"):
                conn.execute(sql)
        # An unused release can still have unsubmitted offline drafts.
        with pytest.raises(DBAPIError, match="Cannot downgrade"):
            command.downgrade(diary_alembic, DIARY)
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (REGISTRY,)
        first = _insert_entry(conn, owner, "v1")
        second = _insert_entry(conn, owner, "v2")
        conn.execute(
            """
            INSERT INTO mood_revisions (entry_id, revision, data, replaced_at)
            VALUES (%s, 1, '{"energy": 4}', now())
            """,
            (first,),
        )
        with pytest.raises(errors.CheckViolation, match="immutable"):
            conn.execute(
                "UPDATE mood_entries SET questionnaire_version = 'v2' WHERE id = %s", (first,)
            )
        with pytest.raises(errors.CheckViolation, match="immutable"):
            conn.execute("UPDATE mood_revisions SET entry_id = %s", (second,))
        conn.execute("DELETE FROM mood_entries WHERE id = %s", (first,))
        assert conn.execute("SELECT count(*) FROM mood_revisions").fetchone() == (0,)
        assert conn.execute("SELECT id, questionnaire_version FROM mood_entries").fetchall() == [
            (second, "v2")
        ]
