"""Normalized, immutable input to a time-bounded wearable read."""

from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.diary import CheckIn
from app.schemas.prompts import Instant

Signal = Literal["steps", "heart_rate", "sleep"]
GOOGLE_WEARABLES_SOURCE = "google-health:google-wearables"
MissingReason = Literal["gap", "absent", "denied", "unsupported", "stale", "malformed"]
Identifier = Annotated[str, Field(min_length=1, pattern=r"^\S+$")]
UNITS = {"steps": "steps", "heart_rate": "bpm", "sleep": "minutes"}


class WearableReading(BaseModel):
    """One version of a source record. A null end denotes a point at start_at."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    subject_id: Identifier
    source: Identifier
    record_id: Identifier
    signal: Signal
    revision: int = Field(strict=True, ge=1)
    start_at: Instant
    end_at: Instant | None = None
    available_at: Instant
    time_zone: Annotated[str, Field(max_length=100), AfterValidator(CheckIn.valid_zone)]
    value: Annotated[float, Field(strict=True, ge=0)] | None
    unit: Literal["steps", "bpm", "minutes"]
    missing_reason: MissingReason | None = None
    is_main_sleep: StrictBool | None = None

    @property
    def identity(self) -> tuple[str, str, Signal, str]:
        return self.subject_id, self.source, self.signal, self.record_id

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.unit != UNITS[self.signal]:
            raise ValueError("Use the canonical unit for this signal.")
        if (self.value is None) != (self.missing_reason is not None):
            raise ValueError("Provide either a value or a missing reason.")
        if self.end_at is not None and self.end_at <= self.start_at:
            raise ValueError("A measurement interval must have positive duration.")
        if self.available_at < (self.end_at or self.start_at):
            raise ValueError("A measurement cannot be available before it finishes.")
        if self.signal == "sleep" and self.value is not None:
            if self.end_at is None or self.is_main_sleep is None:
                raise ValueError("A sleep session needs an end and a main sleep flag.")
            if self.value * 60 > (self.end_at - self.start_at).total_seconds():
                raise ValueError("Minutes asleep cannot exceed the session duration.")
        elif self.is_main_sleep is not None:
            raise ValueError("Only sleep sessions have a main sleep flag.")
        return self


class WearableQuery(BaseModel):
    """The requested measurement window and the independent knowledge cutoff."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject_id: Identifier
    signals: frozenset[Signal]
    start: Instant
    end: Instant
    as_of: Instant

    @model_validator(mode="after")
    def valid_window(self) -> Self:
        if self.start >= self.end:
            raise ValueError("The requested window must have positive duration.")
        return self

    def in_window(self, reading: WearableReading) -> bool:
        if reading.end_at is None:
            return self.start <= reading.start_at < self.end
        if reading.signal == "sleep":
            return self.start < reading.end_at <= self.end
        return self.start <= reading.start_at and reading.end_at <= self.end
