"""Pin the questionnaire release used by each diary entry and all its revisions.

Revision ID: 20261214_000020
Revises: 20261214_000019
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261214_000020"
down_revision: str | None = "20261214_000019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Freeze this seed even as the application registry gains later releases.
V1_SHA256 = "7cbd884dc0e9f1185f62a181817c6b86ad1391141a65aa77b700a87f1234c98b"


def _replace_contract(*, v1_only: bool) -> None:
    # Preserve every other condition from 000019, including the unscored legacy branch.
    predicate = "= 'v1'" if v1_only else "IS NOT NULL"
    op.drop_constraint("ck_mood_entries_contract", "mood_entries", type_="check")
    op.create_check_constraint(
        "ck_mood_entries_contract",
        "mood_entries",
        f"""
        (
            (schema_version = 0 AND label_category_key IS NOT NULL
                AND label_emotion IS NOT NULL AND revision = 1 AND cardinality(emotions) = 0
                AND num_nonnulls(questionnaire_version, client_event_id, time_zone, source,
                    prompt_id, answered_at, clock_quality, pleasantness, activation, energy,
                    stress, activity, social, location) = 0)
            OR
            (schema_version = 1 AND questionnaire_version {predicate}
                AND client_event_id IS NOT NULL AND btrim(time_zone) <> ''
                AND clock_quality IN ('unknown', 'trusted', 'suspect')
                AND answered_at >= entry_at
                AND label_category_key IS NULL AND label_emotion IS NULL
                AND (
                    (source IN ('personal', 'retrospective') AND prompt_id IS NULL)
                    OR (source = 'prompt' AND prompt_id IS NOT NULL
                        AND num_nonnulls(pleasantness, activation, energy, stress) = 4)
                ))
        ) IS TRUE
        """,
    )


def upgrade() -> None:
    versions = op.create_table(
        "questionnaire_versions",
        sa.Column("version", sa.Text, primary_key=True),
        sa.Column("definition_sha256", sa.Text, nullable=False),
        sa.CheckConstraint("btrim(version) <> ''", name="ck_questionnaire_version_name"),
        sa.CheckConstraint(
            "definition_sha256 ~ '^[0-9a-f]{64}$'", name="ck_questionnaire_definition_sha256"
        ),
    )
    op.bulk_insert(versions, [{"version": "v1", "definition_sha256": V1_SHA256}])
    _replace_contract(v1_only=False)
    op.create_foreign_key(
        "fk_mood_entries_questionnaire_version",
        "mood_entries",
        "questionnaire_versions",
        ["questionnaire_version"],
        ["version"],
        ondelete="RESTRICT",
    )

    # A foreign key alone would allow switching an existing observation to a
    # different registered release, or moving its history under another entry.
    op.execute(
        """
        CREATE FUNCTION prevent_questionnaire_rewrite() RETURNS trigger
        LANGUAGE plpgsql AS $body$
        BEGIN
            RAISE EXCEPTION 'Questionnaire releases and their bindings are immutable.'
                USING ERRCODE = '23514';
        END;
        $body$
        """
    )
    op.execute(
        """
        CREATE TRIGGER immutable_questionnaire_release
        BEFORE UPDATE OR DELETE OR TRUNCATE ON questionnaire_versions
        FOR EACH STATEMENT EXECUTE FUNCTION prevent_questionnaire_rewrite()
        """
    )
    op.execute(
        """
        CREATE TRIGGER immutable_entry_questionnaire
        BEFORE UPDATE OF questionnaire_version ON mood_entries
        FOR EACH ROW WHEN (OLD.questionnaire_version IS DISTINCT FROM NEW.questionnaire_version)
        EXECUTE FUNCTION prevent_questionnaire_rewrite()
        """
    )
    op.execute(
        """
        CREATE TRIGGER immutable_revision_entry
        BEFORE UPDATE OF entry_id ON mood_revisions
        FOR EACH ROW WHEN (OLD.entry_id IS DISTINCT FROM NEW.entry_id)
        EXECUTE FUNCTION prevent_questionnaire_rewrite()
        """
    )


def downgrade() -> None:
    op.execute(
        "LOCK TABLE mood_entries, mood_revisions, questionnaire_versions IN ACCESS EXCLUSIVE MODE"
    )
    # Even an unused release could still have drafts awaiting upload. Refuse
    # to discard its identity. Keep the same guard in offline SQL scripts.
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM questionnaire_versions WHERE version <> 'v1') THEN
                RAISE EXCEPTION 'Cannot downgrade without losing questionnaire releases.';
            END IF;
        END;
        $guard$
        """
    )
    op.execute("DROP TRIGGER immutable_revision_entry ON mood_revisions")
    op.execute("DROP TRIGGER immutable_entry_questionnaire ON mood_entries")
    op.drop_constraint("fk_mood_entries_questionnaire_version", "mood_entries", type_="foreignkey")
    _replace_contract(v1_only=True)
    op.drop_table("questionnaire_versions")
    op.execute("DROP FUNCTION prevent_questionnaire_rewrite()")
