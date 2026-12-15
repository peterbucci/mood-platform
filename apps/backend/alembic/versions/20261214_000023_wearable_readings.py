"""Record the first availability of each normalized wearable revision.

Revision ID: 20261214_000023
Revises: 20261214_000022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "20261214_000023"
down_revision: str | None = "20261214_000022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Historical aggregates cannot establish when individual measurements were available.
    op.create_table(
        "wearable_readings",
        sa.Column(
            "user_id", UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("signal", sa.Text, primary_key=True),
        sa.Column("source", sa.Text, primary_key=True),
        sa.Column("record_id", sa.Text, primary_key=True),
        sa.Column("revision", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True)),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("time_zone", sa.Text, nullable=False),
        sa.Column("value", sa.Double),
        sa.Column("unit", sa.Text, nullable=False),
        sa.Column("missing_reason", sa.Text),
        sa.Column("is_main_sleep", sa.Boolean),
        sa.CheckConstraint("revision > 0", name="ck_wearable_revision"),
        sa.CheckConstraint("end_at > start_at", name="ck_wearable_interval"),
        sa.CheckConstraint(
            "available_at >= coalesce(end_at, start_at)", name="ck_wearable_available"
        ),
        sa.CheckConstraint(
            "(signal, unit) IN (('steps', 'steps'), ('heart_rate', 'bpm'), ('sleep', 'minutes'))",
            name="ck_wearable_unit",
        ),
        sa.CheckConstraint(
            "(value IS NULL) = (missing_reason IS NOT NULL)", name="ck_wearable_missing"
        ),
        sa.CheckConstraint(
            "(signal = 'sleep' AND value IS NOT NULL) = (is_main_sleep IS NOT NULL)"
            " AND (is_main_sleep IS NULL OR end_at IS NOT NULL)",
            name="ck_wearable_sleep",
        ),
    )
    op.create_index(
        "ix_wearable_window",
        "wearable_readings",
        ["user_id", "signal", sa.text("(coalesce(end_at, start_at))")],
    )


def downgrade() -> None:
    op.execute("LOCK TABLE wearable_readings IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM wearable_readings) THEN
                RAISE EXCEPTION 'Cannot downgrade without losing wearable readings.';
            END IF;
        END;
        $guard$
        """
    )
    op.drop_table("wearable_readings")
