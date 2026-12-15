"""Record reminder opportunities and clock comparisons separately from answers.

Revision ID: 20261214_000021
Revises: 20261214_000020
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "20261214_000021"
down_revision: str | None = "20261214_000020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A response, skip or deletion can arrive before the schedule sync. Keep their
    # existing owner + prompt IDs independent and never infer prior schedules.
    op.create_table(
        "diary_prompts",
        sa.Column(
            "user_id", UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("prompt_id", UUID(), primary_key=True),
        sa.Column("device_id", UUID()),
        sa.Column("window_number", sa.SmallInteger, nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("time_zone", sa.Text, nullable=False),
        sa.Column(
            "questionnaire_version",
            sa.Text,
            sa.ForeignKey("questionnaire_versions.version", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("window_number BETWEEN 1 AND 3", name="ck_diary_prompts_window"),
        sa.CheckConstraint("btrim(time_zone) <> ''", name="ck_diary_prompts_time_zone"),
    )
    op.create_index("ix_diary_prompts_user_scheduled", "diary_prompts", ["user_id", "scheduled_at"])
    op.create_table(
        "prompt_clock_checks",
        sa.Column(
            "user_id", UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("device_id", UUID(), primary_key=True),
        sa.Column("device_time", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("server_time", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_prompt_clock_checks_user_device_server",
        "prompt_clock_checks",
        ["user_id", "device_id", "server_time"],
    )
    op.add_column("mood_deletions", sa.Column("prompt_id", UUID()))
    op.create_unique_constraint(
        "uq_mood_deletions_user_prompt", "mood_deletions", ["user_id", "prompt_id"]
    )


def downgrade() -> None:
    op.execute(
        "LOCK TABLE mood_deletions, diary_prompts, prompt_clock_checks IN ACCESS EXCLUSIVE MODE"
    )
    op.execute(
        """
        DO $guard$
        BEGIN
            IF EXISTS (SELECT 1 FROM diary_prompts)
                OR EXISTS (SELECT 1 FROM prompt_clock_checks)
                OR EXISTS (SELECT 1 FROM mood_deletions WHERE prompt_id IS NOT NULL)
            THEN
                RAISE EXCEPTION 'Cannot downgrade without losing prompt history.';
            END IF;
        END;
        $guard$
        """
    )
    op.drop_constraint("uq_mood_deletions_user_prompt", "mood_deletions", type_="unique")
    op.drop_column("mood_deletions", "prompt_id")
    op.drop_table("prompt_clock_checks")
    op.drop_table("diary_prompts")
