"""Add delayed wearable snapshots without reclassifying existing diary history.

Revision ID: 20261217_000026
Revises: 20261216_000025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

revision: str = "20261217_000026"
down_revision: str | None = "20261216_000025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Earlier snapshots lack the grant at submission. Never infer it from today's access.
    op.create_table(
        "mood_completions",
        sa.Column("entry_id", UUID(), primary_key=True),
        sa.Column("extractor_version", sa.Text, primary_key=True),
        sa.Column("completion_version", sa.Text, primary_key=True),
        sa.Column("availability_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("grant_id", UUID()),
        sa.Column(
            "granted", ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'::text[]")
        ),
        sa.Column("finalized_at", sa.DateTime(timezone=True)),
        sa.Column("data", JSONB(none_as_null=True)),
        sa.ForeignKeyConstraint(
            ["entry_id", "extractor_version"],
            ["mood_snapshots.entry_id", "mood_snapshots.extractor_version"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "(data IS NULL) = (finalized_at IS NULL)"
            " AND jsonb_typeof(data) = 'object' AND finalized_at >= availability_cutoff",
            name="ck_mood_completions_finalized",
        ),
        sa.CheckConstraint(
            "cardinality(granted) = 0 OR (array_ndims(granted) = 1"
            " AND cardinality(granted) <= 3"
            " AND granted <@ ARRAY['steps', 'heart_rate', 'sleep']::text[])",
            name="ck_mood_completions_granted",
        ),
    )
    op.create_index(
        "ix_mood_completions_pending",
        "mood_completions",
        ["availability_cutoff"],
        postgresql_where=sa.text("finalized_at IS NULL"),
    )


def downgrade() -> None:
    # Pending jobs also contain unique consent and deadline information.
    op.execute("LOCK TABLE mood_completions IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM mood_completions) THEN
                RAISE EXCEPTION 'Cannot downgrade without losing wearable completions.';
            END IF;
        END;
        $guard$
        """
    )
    op.drop_table("mood_completions")
