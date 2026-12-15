"""Record explicit pilot consent and the original measurement plan.

Revision ID: 20261214_000022
Revises: 20261214_000021
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "20261214_000022"
down_revision: str | None = "20261214_000021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Previous reminder schedules never imply consent to a pilot.
    op.create_table(
        "measurement_pilots",
        sa.Column("id", UUID(), primary_key=True),
        sa.Column("user_id", UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_id", UUID(), nullable=False),
        sa.Column(
            "questionnaire_version",
            sa.Text,
            sa.ForeignKey("questionnaire_versions.version", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("protocol_version", sa.Text, nullable=False),
        sa.Column("time_zone", sa.Text, nullable=False),
        sa.Column("preferences", JSONB(none_as_null=True), nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("ends_at > starts_at", name="ck_measurement_pilots_period"),
        sa.CheckConstraint("consented_at <= starts_at", name="ck_measurement_pilots_consent"),
        sa.CheckConstraint(
            "stopped_at IS NULL OR stopped_at >= consented_at", name="ck_measurement_pilots_stop"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(preferences) = 'object'", name="ck_measurement_pilots_preferences"
        ),
    )
    op.create_index(
        "ix_measurement_pilots_user_start", "measurement_pilots", ["user_id", "starts_at"]
    )


def downgrade() -> None:
    # Even a stopped pilot must remain identifiable for prospective exclusion.
    op.execute("LOCK TABLE measurement_pilots IN ACCESS EXCLUSIVE MODE")
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM measurement_pilots) THEN
                RAISE EXCEPTION 'Cannot downgrade without losing pilot history.';
            END IF;
        END;
        $guard$
        """
    )
    op.drop_table("measurement_pilots")
