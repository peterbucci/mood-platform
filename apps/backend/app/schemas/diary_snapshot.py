"""Display fields from a verified snapshot, without device IDs or model inputs."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

from app.schemas.predictors import Omission
from app.schemas.prompts import Instant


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


class DiarySnapshot(BaseModel):
    entry_id: UUID
    cutoff: Instant
    status: Literal["pending", "missing", "partial", "available", "unavailable"]
    extractor_version: Literal["diary-window-v3"] | None = None
    window_start: Instant | None = None
    window_end: Instant | None = None
    signals: DisplaySignals | None = None
