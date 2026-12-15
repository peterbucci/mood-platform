"""Prompt scheduling metadata and private timing reports. No answers or notification copy."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
)

from app import questionnaires
from app.schemas.diary import CheckIn

Instant = Annotated[
    AwareDatetime, BeforeValidator(CheckIn.explicit_datetime), AfterValidator(CheckIn.utc_instant)
]
Window = Annotated[StrictInt, Field(ge=1, le=3)]


class PromptEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt_id: UUID
    window: Window
    scheduled_at: Instant
    time_zone: Annotated[
        str, Field(min_length=1, max_length=100), AfterValidator(CheckIn.valid_zone)
    ]
    questionnaire_version: questionnaires.Version
    delivered_at: Instant | None = None
    started_at: Instant | None = None
    cancelled_at: Instant | None = None

    @field_validator("scheduled_at", "delivered_at", "started_at")
    @classmethod
    def can_calculate_expiry(cls, value: datetime | None) -> datetime | None:
        if value and value.year == 9999:
            raise ValueError("Prompt time is outside the supported range.")
        return value


class PromptSync(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: UUID | None = None
    device_time: Instant
    events: list[PromptEvent] = Field(max_length=100)

    @field_validator("events")
    @classmethod
    def validate_events(cls, events: list[PromptEvent]) -> list[PromptEvent]:
        if len({event.prompt_id for event in events}) != len(events):
            raise ValueError("Supply one observation per prompt.")
        for version in {event.questionnaire_version for event in events}:
            questionnaires.registry.resolve(version)
        return events


class PromptReceipt(BaseModel):
    server_time: Instant
    conflicts: list[UUID]


class PromptRow(PromptEvent):
    status: Literal[
        "pending", "expired", "incomplete", "skipped", "completed", "late", "cancelled", "deleted"
    ]
    expires_at: Instant
    skipped_at: Instant | None
    answered_at: Instant | None
    received_at: Instant | None
    time_to_start_seconds: float | None
    delivery_to_start_seconds: float | None
    time_to_answer_seconds: float | None
    completion_seconds: float | None
    timing_eligible: bool
    exclusions: list[str]


class WindowCounts(BaseModel):
    window: Window
    scheduled: int = 0
    delivered: int = 0
    unknown_delivery: int = 0
    pending: int = 0
    completed: int = 0
    timely: int = 0
    late: int = 0
    skipped: int = 0
    incomplete: int = 0
    expired: int = 0
    missing: int = 0
    cancelled: int = 0
    timing_eligible: int = 0


class PromptReport(BaseModel):
    generated_at: Instant
    windows: list[WindowCounts]
    rows: list[PromptRow]
