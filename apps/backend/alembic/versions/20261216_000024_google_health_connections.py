"""Keep Google Health authorization separate from legacy wearable credentials.

Revision ID: 20261216_000024
Revises: 20261214_000023
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, UUID

revision: str = "20261216_000024"
down_revision: str | None = "20261214_000023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "google_health_connections",
        sa.Column(
            "user_id", UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("status", sa.Text, nullable=False, server_default=sa.text("'disconnected'")),
        sa.Column(
            "granted", ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'::text[]")
        ),
        sa.Column("access_encrypted", sa.Text),
        sa.Column("refresh_encrypted", sa.Text),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("refresh_expires_at", sa.DateTime(timezone=True)),
        sa.Column("state_digest", sa.Text),
        sa.Column("verifier_encrypted", sa.Text),
        sa.Column("state_expires_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('disconnected', 'connected', 'denied', 'reconnect_required')",
            name="ck_google_health_status",
        ),
        sa.CheckConstraint(
            "(status = 'connected' AND coalesce(access_encrypted, '') <> ''"
            " AND coalesce(refresh_encrypted, '') <> '' AND expires_at IS NOT NULL"
            " AND array_ndims(granted) = 1 AND cardinality(granted) BETWEEN 1 AND 3"
            " AND granted <@ ARRAY['steps', 'heart_rate', 'sleep']::text[])"
            " OR (status <> 'connected' AND access_encrypted IS NULL AND refresh_encrypted IS NULL"
            " AND expires_at IS NULL AND refresh_expires_at IS NULL AND cardinality(granted) = 0)",
            name="ck_google_health_grant",
        ),
        sa.CheckConstraint(
            "(state_digest IS NULL AND verifier_encrypted IS NULL AND state_expires_at IS NULL)"
            " OR (coalesce(state_digest, '') <> '' AND coalesce(verifier_encrypted, '') <> ''"
            " AND state_expires_at IS NOT NULL)",
            name="ck_google_health_pending",
        ),
    )


def downgrade() -> None:
    # A disconnected row with no authorization in progress is equivalent to no row.
    op.execute("LOCK TABLE google_health_connections IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM google_health_connections
                WHERE status <> 'disconnected' OR state_digest IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'Cannot downgrade without losing Google Health authorization data.';
            END IF;
        END;
        $guard$
        """
    )
    op.drop_table("google_health_connections")
