from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class FeatureRequest(Base):
    __tablename__ = "requests"
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('pending','fulfilled','canceled')",
            name="ck_requests_status",
        ),
        sa.CheckConstraint(
            "(status != 'pending' OR \"featureId\" IS NULL) "
            "AND (status != 'fulfilled' OR \"featureId\" IS NOT NULL) "
            "AND (status != 'canceled' OR \"featureId\" IS NULL)",
            name="ck_requests_feature_id_consistency",
        ),
        sa.Index("ix_requests_feature_id", "featureId"),
        sa.Index("ix_requests_status", "status"),
        sa.Index("ix_requests_user_status", "userId", "status"),
    )

    id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    user_id: Mapped[str] = mapped_column("userId", sa.Text, nullable=False)
    created_at: Mapped[int] = mapped_column("createdAt", sa.Integer, nullable=False)
    status: Mapped[str] = mapped_column(sa.Text, nullable=False)
    feature_id: Mapped[str | None] = mapped_column(
        "featureId",
        sa.Text,
        sa.ForeignKey("features.id", ondelete="RESTRICT"),
    )
    source: Mapped[str] = mapped_column(sa.Text, nullable=False)
    client_features_json: Mapped[str | None] = mapped_column("clientFeatures", sa.Text)
    attempts: Mapped[int] = mapped_column(
        sa.Integer,
        nullable=False,
        server_default=sa.text("0"),
    )
    next_attempt_at: Mapped[int | None] = mapped_column("nextAttemptAt", sa.Integer)
    last_error_code: Mapped[int | None] = mapped_column("lastErrorCode", sa.Integer)
    last_error_signal: Mapped[str | None] = mapped_column("lastErrorSignal", sa.Text)


class Feature(Base):
    __tablename__ = "features"
    __table_args__ = (sa.Index("ix_features_user_created_at_desc", "userId", "createdAt"),)

    id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    user_id: Mapped[str] = mapped_column("userId", sa.Text, nullable=False)
    created_at: Mapped[int] = mapped_column("createdAt", sa.Integer, nullable=False)
    source: Mapped[str] = mapped_column(sa.Text, nullable=False)
    data: Mapped[str] = mapped_column(sa.Text, nullable=False)
    source_timezone: Mapped[str | None] = mapped_column("sourceTimezone", sa.Text)
    window_start: Mapped[datetime | None] = mapped_column("windowStart", sa.DateTime(timezone=True))
    window_end: Mapped[datetime | None] = mapped_column("windowEnd", sa.DateTime(timezone=True))


class Label(Base):
    __tablename__ = "labels"
    __table_args__ = (
        sa.CheckConstraint(
            "category IN ('energized','calm','stressed','tired')",
            name="ck_labels_category",
        ),
        sa.Index("ix_labels_feature_id", "featureId"),
        sa.Index("ix_labels_request_id", "requestId"),
        sa.Index("ix_labels_user_created_at_desc", "userId", sa.text('"createdAt" DESC')),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column("userId", sa.Text, nullable=False)
    feature_id: Mapped[str] = mapped_column(
        "featureId",
        sa.Text,
        sa.ForeignKey("features.id", ondelete="CASCADE"),
        nullable=False,
    )
    request_id: Mapped[str] = mapped_column(
        "requestId",
        sa.Text,
        sa.ForeignKey("requests.id", ondelete="CASCADE"),
        nullable=False,
    )
    label: Mapped[str | None] = mapped_column(sa.Text)
    emotion_word: Mapped[str] = mapped_column("emotionWord", sa.Text, nullable=False)
    category: Mapped[str] = mapped_column(sa.Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        "createdAt",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class WorkerLock(Base):
    __tablename__ = "worker_locks"
    __table_args__ = (sa.Index("ix_worker_locks_expires_at", "expires_at"),)

    lock_key: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    owner_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class FitbitOAuthState(Base):
    __tablename__ = "fitbit_oauth_states"
    __table_args__ = (sa.Index("ix_fitbit_oauth_states_expires_at", "expires_at"),)

    state: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class FitbitOAuthConnection(Base):
    __tablename__ = "fitbit_oauth_connections"
    __table_args__ = (sa.Index("ix_fitbit_oauth_connections_expires_at", "expires_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    fitbit_user_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    access_token: Mapped[str] = mapped_column(sa.Text, nullable=False)
    refresh_token: Mapped[str] = mapped_column(sa.Text, nullable=False)
    scope: Mapped[str] = mapped_column(sa.Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class FitbitToken(Base):
    __tablename__ = "fitbit_tokens"
    __table_args__ = (sa.Index("ix_fitbit_tokens_expires_at", "expires_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    fitbit_user_id: Mapped[str | None] = mapped_column(sa.Text)
    access_token: Mapped[str] = mapped_column(sa.Text, nullable=False)
    refresh_token: Mapped[str] = mapped_column(sa.Text, nullable=False)
    scope: Mapped[str] = mapped_column(sa.Text, nullable=False)
    needs_reauth: Mapped[bool] = mapped_column(
        sa.Boolean,
        nullable=False,
        server_default=sa.text("false"),
    )
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class IntegrationSettings(Base):
    __tablename__ = "integration_settings"
    __table_args__ = (sa.CheckConstraint("id = 1", name="ck_integration_settings_singleton"),)

    id: Mapped[int] = mapped_column(sa.Integer, primary_key=True, server_default=sa.text("1"))
    fitbit_client_id: Mapped[str | None] = mapped_column(sa.Text)
    fitbit_client_secret_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    fitbit_redirect_uri: Mapped[str | None] = mapped_column(sa.Text)
    fitbit_oauth_scope: Mapped[str | None] = mapped_column(sa.Text)
    fitbit_subscriber_id: Mapped[str | None] = mapped_column(sa.Text)
    fitbit_webhook_secret_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class WebhookJob(Base):
    __tablename__ = "webhook_jobs"
    __table_args__ = (
        sa.Index("ix_webhook_jobs_status_created_at", "status", "created_at"),
        sa.Index(
            "ix_webhook_jobs_user_status_created_at_desc",
            "user_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    fitbit_user_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    job_type: Mapped[str] = mapped_column(sa.Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(sa.Text, nullable=False)
    status: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        server_default=sa.text("'pending'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )


class FeatureSetMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    captured_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )
    extractor_version: Mapped[str] = mapped_column(sa.Text, nullable=False)
    window_start: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    source_timezone: Mapped[str] = mapped_column(sa.Text, nullable=False)


class PersonalFeatures(FeatureSetMixin, Base):
    __tablename__ = "personal_features"
    __table_args__ = (
        sa.Index(
            "ix_personal_features_user_captured_at_desc",
            "user_id",
            sa.text("captured_at DESC"),
        ),
        sa.Index("ix_personal_features_extractor_version", "extractor_version"),
    )

    age_years: Mapped[int | None] = mapped_column(sa.Integer)
    sex: Mapped[str | None] = mapped_column(sa.Text)
    height_cm: Mapped[Decimal | None] = mapped_column(sa.Numeric(5, 2))
    weight_kg: Mapped[Decimal | None] = mapped_column(sa.Numeric(5, 2))
    smoker: Mapped[bool | None] = mapped_column(sa.Boolean)


class DailyFeatures(FeatureSetMixin, Base):
    __tablename__ = "daily_features"
    __table_args__ = (
        sa.Index("ix_daily_features_user_captured_at_desc", "user_id", sa.text("captured_at DESC")),
        sa.Index("ix_daily_features_extractor_version", "extractor_version"),
    )

    water_ml: Mapped[int | None] = mapped_column(sa.Integer)
    mindfulness_minutes: Mapped[int | None] = mapped_column(sa.Integer)
    screen_time_minutes: Mapped[int | None] = mapped_column(sa.Integer)


class SleepFeatures(FeatureSetMixin, Base):
    __tablename__ = "sleep_features"
    __table_args__ = (
        sa.Index("ix_sleep_features_user_captured_at_desc", "user_id", sa.text("captured_at DESC")),
        sa.Index("ix_sleep_features_extractor_version", "extractor_version"),
    )

    total_sleep_minutes: Mapped[int | None] = mapped_column(sa.Integer)
    deep_sleep_minutes: Mapped[int | None] = mapped_column(sa.Integer)
    sleep_efficiency_pct: Mapped[Decimal | None] = mapped_column(sa.Numeric(5, 2))


class StepsFeatures(FeatureSetMixin, Base):
    __tablename__ = "steps_features"
    __table_args__ = (
        sa.Index("ix_steps_features_user_captured_at_desc", "user_id", sa.text("captured_at DESC")),
        sa.Index("ix_steps_features_extractor_version", "extractor_version"),
    )

    steps_count: Mapped[int | None] = mapped_column(sa.Integer)
    distance_km: Mapped[Decimal | None] = mapped_column(sa.Numeric(6, 2))
    floors_climbed: Mapped[int | None] = mapped_column(sa.Integer)


class ExerciseFeatures(FeatureSetMixin, Base):
    __tablename__ = "exercise_features"
    __table_args__ = (
        sa.Index(
            "ix_exercise_features_user_captured_at_desc",
            "user_id",
            sa.text("captured_at DESC"),
        ),
        sa.Index("ix_exercise_features_extractor_version", "extractor_version"),
    )

    active_minutes: Mapped[int | None] = mapped_column(sa.Integer)
    workout_count: Mapped[int | None] = mapped_column(sa.Integer)
    vigorous_minutes: Mapped[int | None] = mapped_column(sa.Integer)


class HrFeatures(FeatureSetMixin, Base):
    __tablename__ = "hr_features"
    __table_args__ = (
        sa.Index("ix_hr_features_user_captured_at_desc", "user_id", sa.text("captured_at DESC")),
        sa.Index("ix_hr_features_extractor_version", "extractor_version"),
    )

    avg_bpm: Mapped[int | None] = mapped_column(sa.Integer)
    min_bpm: Mapped[int | None] = mapped_column(sa.Integer)
    max_bpm: Mapped[int | None] = mapped_column(sa.Integer)


class RestingHrFeatures(FeatureSetMixin, Base):
    __tablename__ = "resting_hr_features"
    __table_args__ = (
        sa.Index(
            "ix_resting_hr_features_user_captured_at_desc",
            "user_id",
            sa.text("captured_at DESC"),
        ),
        sa.Index("ix_resting_hr_features_extractor_version", "extractor_version"),
    )

    resting_bpm: Mapped[int | None] = mapped_column(sa.Integer)
    baseline_shift_bpm: Mapped[int | None] = mapped_column(sa.Integer)


class CalorieFeatures(FeatureSetMixin, Base):
    __tablename__ = "calorie_features"
    __table_args__ = (
        sa.Index(
            "ix_calorie_features_user_captured_at_desc",
            "user_id",
            sa.text("captured_at DESC"),
        ),
        sa.Index("ix_calorie_features_extractor_version", "extractor_version"),
    )

    calories_consumed_kcal: Mapped[int | None] = mapped_column(sa.Integer)
    calories_burned_kcal: Mapped[int | None] = mapped_column(sa.Integer)
    net_calories_kcal: Mapped[int | None] = mapped_column(sa.Integer)


class QuestionnaireVersion(Base):
    """Append-only release identities. The full definitions ship in registry.json."""

    __tablename__ = "questionnaire_versions"
    __table_args__ = (
        sa.CheckConstraint("btrim(version) <> ''", name="ck_questionnaire_version_name"),
        sa.CheckConstraint(
            "definition_sha256 ~ '^[0-9a-f]{64}$'", name="ck_questionnaire_definition_sha256"
        ),
    )

    version: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    definition_sha256: Mapped[str] = mapped_column(sa.Text)


class MoodEntry(Base):
    __tablename__ = "mood_entries"
    __table_args__ = (
        sa.CheckConstraint(
            "label_category_key IN ('energized','calm','stressed','tired')",
            name="ck_mood_entries_label_category_key",
        ),
        sa.Index("ix_mood_entries_user_entry_at_desc", "user_id", sa.text("entry_at DESC")),
        sa.UniqueConstraint("user_id", "client_event_id", name="uq_mood_entries_user_event"),
        sa.UniqueConstraint("user_id", "prompt_id", name="uq_mood_entries_user_prompt"),
        *(
            sa.CheckConstraint(f"{field} BETWEEN 1 AND 7", name=f"ck_mood_entries_{field}")
            for field in ("pleasantness", "activation", "energy", "stress")
        ),
        sa.CheckConstraint(
            "(revision = 1 AND revised_at IS NULL) OR (revision > 1 AND revised_at IS NOT NULL)",
            name="ck_mood_entries_revision",
        ),
        # PostgreSQL accepts UNKNOWN in a CHECK. Require TRUE to reject missing metadata.
        sa.CheckConstraint(
            """
            (
                (schema_version = 0 AND label_category_key IS NOT NULL
                    AND label_emotion IS NOT NULL AND revision = 1 AND cardinality(emotions) = 0
                    AND num_nonnulls(questionnaire_version, client_event_id, time_zone, source,
                        prompt_id, answered_at, clock_quality, pleasantness, activation, energy,
                        stress, activity, social, location) = 0)
                OR
                (schema_version = 1 AND questionnaire_version IS NOT NULL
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
            name="ck_mood_entries_contract",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now()"),
    )
    entry_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    label_category_key: Mapped[str | None] = mapped_column(sa.Text)
    label_emotion: Mapped[str | None] = mapped_column(sa.Text)
    note: Mapped[str | None] = mapped_column(sa.Text)

    # Schema 0 keeps the original categorical rows. Schema 1 reuses entry_at for
    # observed_at and created_at for received_at without reconstructing legacy times.
    schema_version: Mapped[int] = mapped_column(sa.SmallInteger, server_default=sa.text("0"))
    questionnaire_version: Mapped[str | None] = mapped_column(
        sa.Text,
        sa.ForeignKey(
            "questionnaire_versions.version",
            name="fk_mood_entries_questionnaire_version",
            ondelete="RESTRICT",
        ),
    )
    client_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    time_zone: Mapped[str | None] = mapped_column(sa.Text)
    source: Mapped[str | None] = mapped_column(sa.Text)
    prompt_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    answered_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    clock_quality: Mapped[str | None] = mapped_column(sa.Text)
    pleasantness: Mapped[int | None] = mapped_column(sa.SmallInteger)
    activation: Mapped[int | None] = mapped_column(sa.SmallInteger)
    energy: Mapped[int | None] = mapped_column(sa.SmallInteger)
    stress: Mapped[int | None] = mapped_column(sa.SmallInteger)
    emotions: Mapped[list[str]] = mapped_column(ARRAY(sa.Text), server_default=sa.text("'{}'"))
    activity: Mapped[str | None] = mapped_column(sa.Text)
    social: Mapped[str | None] = mapped_column(sa.Text)
    location: Mapped[str | None] = mapped_column(sa.Text)
    revision: Mapped[int] = mapped_column(sa.Integer, server_default=sa.text("1"))
    revised_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))

    personal_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("personal_features.id", ondelete="RESTRICT"),
    )
    daily_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("daily_features.id", ondelete="RESTRICT"),
    )
    sleep_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("sleep_features.id", ondelete="RESTRICT"),
    )
    steps_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("steps_features.id", ondelete="RESTRICT"),
    )
    exercise_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("exercise_features.id", ondelete="RESTRICT"),
    )
    hr_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("hr_features.id", ondelete="RESTRICT"),
    )
    resting_hr_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("resting_hr_features.id", ondelete="RESTRICT"),
    )
    calorie_features_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("calorie_features.id", ondelete="RESTRICT"),
    )


class MoodRevision(Base):
    """Superseded answers. Immutable observation metadata stays on the entry."""

    __tablename__ = "mood_revisions"
    __table_args__ = (sa.CheckConstraint("revision > 0", name="ck_mood_revisions_positive"),)

    entry_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("mood_entries.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(sa.Integer, primary_key=True)
    data: Mapped[dict[str, object]] = mapped_column(JSONB(none_as_null=True))
    replaced_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))


class GoogleHealthConnection(Base):
    """One owner's grant and a separate, short-lived authorization attempt."""

    __tablename__ = "google_health_connections"
    __table_args__ = (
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

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(sa.Text, server_default=sa.text("'disconnected'"))
    # Identifies the consent, not the access token, so a refresh keeps the same ID.
    grant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    granted: Mapped[list[str]] = mapped_column(
        ARRAY(sa.Text), server_default=sa.text("'{}'::text[]")
    )
    access_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    refresh_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    expires_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    refresh_expires_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    state_digest: Mapped[str | None] = mapped_column(sa.Text)
    verifier_encrypted: Mapped[str | None] = mapped_column(sa.Text)
    state_expires_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))


class WearableSyncState(Base):
    """Last attempt and committed high-water mark, independent of diary entries."""

    __tablename__ = "wearable_sync_states"
    __table_args__ = (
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

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    signal: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    status: Mapped[str] = mapped_column(sa.Text)
    through: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    last_attempt_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    latest_reading_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    retry_after: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))


class WearableRevision(Base):
    """First receipt of a source revision, independent of check-ins and snapshot jobs."""

    __tablename__ = "wearable_readings"
    __table_args__ = (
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
        sa.Index(
            "ix_wearable_window", "user_id", "signal", sa.text("(coalesce(end_at, start_at))")
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    signal: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    source: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    record_id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    revision: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True, autoincrement=False)
    start_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    time_zone: Mapped[str] = mapped_column(sa.Text)
    value: Mapped[float | None] = mapped_column(sa.Double)
    unit: Mapped[str] = mapped_column(sa.Text)
    missing_reason: Mapped[str | None] = mapped_column(sa.Text)
    is_main_sleep: Mapped[bool | None] = mapped_column(sa.Boolean)


class MoodSnapshot(Base):
    """One pending or completed enrichment per diary entry and extractor version."""

    __tablename__ = "mood_snapshots"
    __table_args__ = (
        sa.CheckConstraint(
            "(data IS NULL) = (fulfilled_at IS NULL)", name="ck_mood_snapshots_fulfillment"
        ),
    )

    entry_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("mood_entries.id", ondelete="CASCADE"), primary_key=True
    )
    extractor_version: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    fulfilled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    data: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))


class MoodCompletion(Base):
    """A separately versioned follow-up to a specific real-time snapshot."""

    __tablename__ = "mood_completions"
    __table_args__ = (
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
        sa.CheckConstraint(
            "request_signals IS NULL OR (request_signals <@ granted"
            " AND coalesce(array_ndims(request_signals), 1) = 1"
            " AND cardinality(request_signals) = ('steps' = ANY(request_signals))::int"
            " + ('heart_rate' = ANY(request_signals))::int"
            " + ('sleep' = ANY(request_signals))::int) IS TRUE",
            name="ck_mood_completions_request_signals",
        ),
        sa.CheckConstraint(
            "(preview IS NULL OR jsonb_typeof(preview) = 'object')"
            " AND ((preview IS NULL AND NOT preview_due)"
            " OR (request_signals IS NOT NULL AND finalized_at IS NULL))"
            " AND (finalized_at IS NULL OR coalesce(cardinality(request_signals), 0) = 0)",
            name="ck_mood_completions_preview",
        ),
        sa.Index(
            "ix_mood_completions_pending",
            "availability_cutoff",
            postgresql_where=sa.text("finalized_at IS NULL"),
        ),
    )

    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    extractor_version: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    completion_version: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    availability_cutoff: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    # A replacement grant must not authorize new data for an existing follow-up.
    grant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    granted: Mapped[list[str]] = mapped_column(
        ARRAY(sa.Text), server_default=sa.text("'{}'::text[]")
    )
    # NULL means no opt-in. An empty array means no remaining on-demand requests.
    request_signals: Mapped[list[str] | None] = mapped_column(ARRAY(sa.Text))
    preview: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))
    preview_due: Mapped[bool] = mapped_column(sa.Boolean, server_default=sa.false())
    finalized_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    data: Mapped[dict[str, object] | None] = mapped_column(JSONB(none_as_null=True))


class MoodDeletion(Base):
    """Identifiers only, to suppress retries and invalidate exports after physical deletion."""

    __tablename__ = "mood_deletions"
    __table_args__ = (
        sa.UniqueConstraint("user_id", "prompt_id", name="uq_mood_deletions_user_prompt"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    client_event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    deleted_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )
    prompt_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class PromptSkip(Base):
    """A skipped prompt has no diary event or imputed response."""

    __tablename__ = "prompt_skips"

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    prompt_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    skipped_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.text("now()")
    )


class DiaryPrompt(Base):
    """An opportunity exists independently of its optional diary response."""

    __tablename__ = "diary_prompts"
    __table_args__ = (
        sa.CheckConstraint("window_number BETWEEN 1 AND 3", name="ck_diary_prompts_window"),
        sa.CheckConstraint("btrim(time_zone) <> ''", name="ck_diary_prompts_time_zone"),
        sa.Index("ix_diary_prompts_user_scheduled", "user_id", "scheduled_at"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    prompt_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    device_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    window_number: Mapped[int] = mapped_column(sa.SmallInteger)
    scheduled_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    time_zone: Mapped[str] = mapped_column(sa.Text)
    questionnaire_version: Mapped[str] = mapped_column(
        sa.ForeignKey("questionnaire_versions.version", ondelete="RESTRICT")
    )
    delivered_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))


class PromptClockCheck(Base):
    """Preserve the device and server instants for each clock comparison."""

    __tablename__ = "prompt_clock_checks"
    __table_args__ = (
        sa.Index(
            "ix_prompt_clock_checks_user_device_server", "user_id", "device_id", "server_time"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    device_time: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), primary_key=True)
    server_time: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))


class MeasurementPilot(Base):
    """Private enrollment and original sampling plan for one excluded pilot."""

    __tablename__ = "measurement_pilots"
    __table_args__ = (
        sa.CheckConstraint("ends_at > starts_at", name="ck_measurement_pilots_period"),
        sa.CheckConstraint("consented_at <= starts_at", name="ck_measurement_pilots_consent"),
        sa.CheckConstraint(
            "stopped_at IS NULL OR stopped_at >= consented_at", name="ck_measurement_pilots_stop"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(preferences) = 'object'", name="ck_measurement_pilots_preferences"
        ),
        sa.Index("ix_measurement_pilots_user_start", "user_id", "starts_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"))
    device_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    questionnaire_version: Mapped[str] = mapped_column(
        sa.ForeignKey("questionnaire_versions.version", ondelete="RESTRICT")
    )
    protocol_version: Mapped[str] = mapped_column(sa.Text)
    time_zone: Mapped[str] = mapped_column(sa.Text)
    preferences: Mapped[dict[str, object]] = mapped_column(JSONB(none_as_null=True))
    consented_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    starts_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
