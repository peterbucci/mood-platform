"""Owner display and private sensor export contracts. Both omit raw device identifiers."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.schemas.predictors import Omission, SensorPredictors
from app.schemas.prompts import Instant
from app.schemas.wearable import GOOGLE_WEARABLES_SOURCE, Signal


class DisplayReading(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source: Literal["fitbit", "google_health", "demo", "wearable"] | None
    value: float | None
    coverage: float
    latest_at: Instant | None
    available_at: Instant | None
    missing_reason: Omission | None

    @field_validator("source", mode="before")
    @classmethod
    def display_source(cls, source: str | None) -> str | None:
        if source == GOOGLE_WEARABLES_SOURCE:
            return "google_health"
        return source if source in (None, "fitbit", "google_health", "demo") else "wearable"


class MinuteReading(DisplayReading):
    unit: Literal["steps", "bpm"]
    observed_minutes: int


class SleepReading(DisplayReading):
    unit: Literal["minutes"]
    wake_date: date | None
    time_zone: str | None


class DisplaySignals(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    steps: MinuteReading
    heart_rate: MinuteReading
    sleep: SleepReading

    def status(self) -> Literal["missing", "partial", "available"]:
        readings = (self.steps, self.heart_rate, self.sleep)
        if all(item.value is None for item in readings):
            return "missing"
        if any(item.missing_reason or item.coverage < 1 for item in readings):
            return "partial"
        return "available"


class _Readings(BaseModel):
    status: Literal["pending", "missing", "partial", "available", "unavailable"]
    extractor_version: Literal["diary-window-v3"] | None = None
    window_start: Instant | None = None
    window_end: Instant | None = None
    signals: DisplaySignals | None = None


class DiarySnapshot(_Readings):
    entry_id: UUID
    cutoff: Instant


WatchState = Literal[
    "ready",
    "waiting",
    "disabled",
    "denied",
    "unsupported",
    "temporary_error",
    "reconnect_required",
    "disconnected",
    "expired",
]


class WatchProgress(BaseModel):
    state: WatchState
    received_later: bool


class WatchReadings(DiarySnapshot):
    watch_status: dict[Signal, WatchProgress] | None = None


class SnapshotView(_Readings):
    availability_cutoff: Instant | None = None
    finalized_at: Instant | None = None
    completion_version: Literal["diary-completed-v1"] | None = None


class SnapshotPair(BaseModel):
    entry_id: UUID
    revision: int
    observed_at: Instant
    retrospective: bool
    real_time: SnapshotView
    completed: SnapshotView


class ExportedView(SnapshotView):
    predictors: SensorPredictors = Field(default_factory=SensorPredictors)
    ineligibility_reason: Literal["retrospective", "no_usable_signals"] | None = None

    @field_serializer("predictors")
    def numeric_only(self, value: SensorPredictors) -> dict[str, float]:
        return value.model_dump(exclude_none=True)


class ExportedPair(SnapshotPair):
    real_time: ExportedView
    completed: ExportedView


class SnapshotExport(BaseModel):
    format: Literal["wearable-snapshots-v1"] = "wearable-snapshots-v1"
    default_view: Literal["real_time"] = "real_time"
    rows: list[ExportedPair]
