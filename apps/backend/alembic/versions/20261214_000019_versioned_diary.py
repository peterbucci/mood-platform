"""Preserve historical categories in place and add the v1 diary contract.

Revision ID: 20261214_000019
Revises: 20260309_000018
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

revision: str = "20261214_000019"
down_revision: str | None = "20260309_000018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RATINGS = ("pleasantness", "activation", "energy", "stress")
LEGACY_LABELS = ("label_category_key", "label_emotion")


def _columns() -> tuple[sa.Column, ...]:
    return (
        sa.Column("schema_version", sa.SmallInteger, nullable=False, server_default=sa.text("0")),
        sa.Column("questionnaire_version", sa.Text),
        sa.Column("client_event_id", UUID()),
        sa.Column("time_zone", sa.Text),
        sa.Column("source", sa.Text),
        sa.Column("prompt_id", UUID()),
        sa.Column("answered_at", sa.DateTime(timezone=True)),
        sa.Column("clock_quality", sa.Text),
        *(sa.Column(field, sa.SmallInteger) for field in RATINGS),
        sa.Column("emotions", ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("activity", sa.Text),
        sa.Column("social", sa.Text),
        sa.Column("location", sa.Text),
        sa.Column("revision", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.Column("revised_at", sa.DateTime(timezone=True)),
    )


def _entry_id() -> sa.Column:
    return sa.Column(
        "entry_id", UUID(), sa.ForeignKey("mood_entries.id", ondelete="CASCADE"), primary_key=True
    )


def _user_id() -> sa.Column:
    return sa.Column(
        "user_id", UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )


def upgrade() -> None:
    # Existing rows acquire schema 0. Keep their original timestamps, labels and
    # feature references intact. Do not copy rows from the separate labels table.
    for field in LEGACY_LABELS:
        op.alter_column("mood_entries", field, existing_type=sa.Text(), nullable=True)
    for column in _columns():
        op.add_column("mood_entries", column)

    op.create_unique_constraint(
        "uq_mood_entries_user_event", "mood_entries", ["user_id", "client_event_id"]
    )
    op.create_unique_constraint(
        "uq_mood_entries_user_prompt", "mood_entries", ["user_id", "prompt_id"]
    )
    for field in RATINGS:
        op.create_check_constraint(
            f"ck_mood_entries_{field}", "mood_entries", f"{field} BETWEEN 1 AND 7"
        )
    op.create_check_constraint(
        "ck_mood_entries_revision",
        "mood_entries",
        "(revision = 1 AND revised_at IS NULL) OR (revision > 1 AND revised_at IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_mood_entries_contract",
        "mood_entries",
        """
        (
            (schema_version = 0 AND label_category_key IS NOT NULL
                AND label_emotion IS NOT NULL AND revision = 1 AND cardinality(emotions) = 0
                AND num_nonnulls(questionnaire_version, client_event_id, time_zone, source,
                    prompt_id, answered_at, clock_quality, pleasantness, activation, energy,
                    stress, activity, social, location) = 0)
            OR
            (schema_version = 1 AND questionnaire_version = 'v1'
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
    op.create_table(
        "mood_revisions",
        _entry_id(),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("data", JSONB(), nullable=False),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision > 0", name="ck_mood_revisions_positive"),
    )
    op.create_table(
        "mood_snapshots",
        _entry_id(),
        sa.Column("extractor_version", sa.Text, primary_key=True),
        sa.Column("fulfilled_at", sa.DateTime(timezone=True)),
        sa.Column("data", JSONB()),
        sa.CheckConstraint(
            "(data IS NULL) = (fulfilled_at IS NULL)", name="ck_mood_snapshots_fulfillment"
        ),
    )
    op.create_table(
        "mood_deletions",
        _user_id(),
        sa.Column("client_event_id", UUID(), primary_key=True),
        sa.Column("entry_id", UUID(), nullable=False),
        sa.Column(
            "deleted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "prompt_skips",
        _user_id(),
        sa.Column("prompt_id", UUID(), primary_key=True),
        sa.Column(
            "skipped_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    # Prevent concurrent writes between inspecting the new state and dropping it.
    op.execute(
        "LOCK TABLE mood_entries, mood_revisions, mood_snapshots, mood_deletions, prompt_skips "
        "IN ACCESS EXCLUSIVE MODE"
    )
    # The guard runs in PostgreSQL even when the migration is exported with --sql.
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM mood_entries WHERE schema_version <> 0)
                OR EXISTS (SELECT 1 FROM mood_revisions)
                OR EXISTS (SELECT 1 FROM mood_snapshots)
                OR EXISTS (SELECT 1 FROM mood_deletions)
                OR EXISTS (SELECT 1 FROM prompt_skips)
            THEN
                RAISE EXCEPTION 'Cannot downgrade without losing diary data.'
                    USING HINT = 'Restore a verified backup instead.';
            END IF;
        END;
        $guard$
        """
    )

    for table in ("prompt_skips", "mood_deletions", "mood_snapshots", "mood_revisions"):
        op.drop_table(table)
    for field in (*RATINGS, "revision", "contract"):
        op.drop_constraint(f"ck_mood_entries_{field}", "mood_entries", type_="check")
    for suffix in ("event", "prompt"):
        op.drop_constraint(f"uq_mood_entries_user_{suffix}", "mood_entries", type_="unique")
    for column in _columns():
        op.drop_column("mood_entries", column.name)
    for field in LEGACY_LABELS:
        op.alter_column("mood_entries", field, existing_type=sa.Text(), nullable=False)
