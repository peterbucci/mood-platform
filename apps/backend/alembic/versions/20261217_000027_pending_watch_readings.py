"""Track opt-in check-in sync requests, provisional readings and provider backoff.

Revision ID: 20261217_000027
Revises: 20261217_000026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "20261217_000027"
down_revision: str | None = "20261217_000026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("wearable_sync_states", sa.Column("retry_after", sa.DateTime(timezone=True)))
    # Leave historical jobs unrequested, even if the diary has an active grant today.
    op.add_column("mood_completions", sa.Column("request_signals", ARRAY(sa.Text)))
    op.add_column("mood_completions", sa.Column("preview", JSONB(none_as_null=True)))
    op.add_column(
        "mood_completions",
        sa.Column("preview_due", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    # Each requested scope must be granted and occur once. Reject NULL members too.
    op.create_check_constraint(
        "ck_mood_completions_request_signals",
        "mood_completions",
        "request_signals IS NULL OR (request_signals <@ granted"
        " AND coalesce(array_ndims(request_signals), 1) = 1"
        " AND cardinality(request_signals) = ('steps' = ANY(request_signals))::int"
        " + ('heart_rate' = ANY(request_signals))::int"
        " + ('sleep' = ANY(request_signals))::int) IS TRUE",
    )
    op.create_check_constraint(
        "ck_mood_completions_preview",
        "mood_completions",
        "(preview IS NULL OR jsonb_typeof(preview) = 'object')"
        " AND ((preview IS NULL AND NOT preview_due)"
        " OR (request_signals IS NOT NULL AND finalized_at IS NULL))"
        " AND (finalized_at IS NULL OR coalesce(cardinality(request_signals), 0) = 0)",
    )


def downgrade() -> None:
    op.execute("LOCK TABLE wearable_sync_states, mood_completions IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM wearable_sync_states WHERE retry_after IS NOT NULL)
                OR EXISTS (
                    SELECT 1 FROM mood_completions
                    WHERE request_signals IS NOT NULL OR preview IS NOT NULL OR preview_due
                )
            THEN
                RAISE EXCEPTION 'Cannot downgrade without losing check-in sync state.';
            END IF;
        END;
        $guard$
        """
    )
    op.drop_constraint("ck_mood_completions_preview", "mood_completions", type_="check")
    op.drop_constraint("ck_mood_completions_request_signals", "mood_completions", type_="check")
    op.drop_column("mood_completions", "preview_due")
    op.drop_column("mood_completions", "preview")
    op.drop_column("mood_completions", "request_signals")
    op.drop_column("wearable_sync_states", "retry_after")
