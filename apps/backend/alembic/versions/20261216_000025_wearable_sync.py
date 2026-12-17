"""Track per-signal wearable sync and distinguish consecutive Google grants.

Revision ID: 20261216_000025
Revises: 20261216_000024
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "20261216_000025"
down_revision: str | None = "20261216_000024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("google_health_connections", sa.Column("grant_id", UUID()))
    op.create_table(
        "wearable_sync_states",
        sa.Column(
            "user_id", UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("signal", sa.Text, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("through", sa.DateTime(timezone=True)),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("latest_reading_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "signal IN ('steps', 'heart_rate', 'sleep')", name="ck_wearable_sync_signal"
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'absent', 'unsupported', 'denied', 'error')",
            name="ck_wearable_sync_status",
        ),
        sa.CheckConstraint(
            "(through IS NULL) = (last_success_at IS NULL)"
            " AND (status NOT IN ('ok', 'absent') OR through IS NOT NULL)"
            " AND through <= last_success_at AND last_success_at <= last_attempt_at"
            " AND (latest_reading_at IS NULL OR through IS NOT NULL)"
            " AND latest_reading_at <= through",
            name="ck_wearable_sync_times",
        ),
    )


def downgrade() -> None:
    op.execute(
        "LOCK TABLE google_health_connections, wearable_sync_states IN ACCESS EXCLUSIVE MODE"
    )
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM wearable_sync_states)
                OR EXISTS (SELECT 1 FROM google_health_connections WHERE grant_id IS NOT NULL)
            THEN
                RAISE EXCEPTION 'Cannot downgrade without losing wearable sync state.';
            END IF;
        END;
        $guard$
        """
    )
    op.drop_table("wearable_sync_states")
    op.drop_column("google_health_connections", "grant_id")
