"""Version-aware diary contract. Keep the original /moods payload separately compatible."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

from app import questionnaires

Rating = Annotated[StrictInt, Field(ge=1, le=7)]
Source = Literal["personal", "prompt", "retrospective"]
Clock = Literal["unknown", "trusted", "suspect"]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Answers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pleasantness: Rating | None = None
    activation: Rating | None = None
    energy: Rating | None = None
    stress: Rating | None = None
    emotions: list[str] = Field(default_factory=list)
    activity: str | None = None
    social: str | None = None
    location: str | None = None
    note: Note | None = None

    @field_validator("note")
    @classmethod
    def storable_note(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("Notes cannot contain a null character.")
        return value

    @field_validator("emotions")
    @classmethod
    def distinct_emotions(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Each emotion may be selected only once.")
        return sorted(value)


class CheckIn(Answers):
    questionnaire_version: questionnaires.Version
    client_event_id: UUID
    observed_at: AwareDatetime
    answered_at: AwareDatetime
    time_zone: str = Field(min_length=1, max_length=100)
    source: Source
    prompt_id: UUID | None = None
    clock_quality: Clock = "unknown"

    @property
    def complete(self) -> bool:
        release = questionnaires.registry.resolve(self.questionnaire_version)
        return all(getattr(self, name) is not None for name in release.required_ratings)

    @field_validator("time_zone")
    @classmethod
    def valid_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Use an IANA time zone.") from exc
        return value

    @field_validator("observed_at", "answered_at", mode="before")
    @classmethod
    def explicit_datetime(cls, value: object) -> object:
        if isinstance(value, datetime) or (isinstance(value, str) and "T" in value):
            return value
        raise ValueError("Use a timestamp with an explicit offset.")

    @field_validator("observed_at", "answered_at")
    @classmethod
    def utc_instant(cls, value: datetime) -> datetime:
        try:
            return value.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Timestamp falls outside the supported UTC range.") from exc

    @model_validator(mode="after")
    def coherent_response(self) -> Self:
        if self.answered_at < self.observed_at:
            raise ValueError("Completion cannot precede observation.")
        if (self.source == "prompt") != (self.prompt_id is not None):
            raise ValueError("Only a prompted response requires a prompt ID.")
        # Reconstructing an edit or replay uses the original instrument, never today's default.
        release = questionnaires.registry.resolve(self.questionnaire_version)
        for context in release.contexts:
            value = getattr(self, context.key)
            if value is not None and value not in context.options:
                raise ValueError(f"Invalid {context.key} for this questionnaire.")
        if not set(self.emotions).issubset(release.emotions):
            raise ValueError("Invalid emotion for this questionnaire.")
        if self.note and len(self.note) > release.note_max_length:
            raise ValueError("The note exceeds this questionnaire's limit.")
        if self.source == "prompt":
            if not self.complete:
                raise ValueError("Complete all four ratings or skip the prompt.")
        elif sum(getattr(self, key) is not None for key in release.required_ratings) < (
            release.personal_min_ratings
        ):
            raise ValueError("This questionnaire requires more ratings.")
        if not any(getattr(self, name) for name in Answers.model_fields):
            raise ValueError("Record at least one rating or detail.")
        return self


class Correction(Answers):
    expected_revision: Annotated[StrictInt, Field(ge=1)]

    @model_validator(mode="after")
    def has_change(self) -> Self:
        if not self.model_fields_set.intersection(Answers.model_fields):
            raise ValueError("Supply at least one field to correct.")
        return self


class DiarySummaryRow(BaseModel):
    """A current observation without notes, context, prompt identifiers or sensor payloads."""

    id: UUID
    observed_at: Annotated[AwareDatetime, AfterValidator(CheckIn.utc_instant)]
    local_date: date
    revision: int
    schema_version: Literal[0, 1]
    questionnaire_version: str | None
    source: Source | Literal["legacy"]
    pleasantness: Rating | None
    activation: Rating | None
    energy: Rating | None
    stress: Rating | None
    label_category_key: str | None
    label_emotion: str | None


class DiarySummary(BaseModel):
    start_date: date
    end_date: date
    time_zone: str
    rows: list[DiarySummaryRow]


class WatchCoverage(BaseModel):
    """Check-ins with recorded values, independent of study eligibility."""

    start_date: date
    end_date: date
    time_zone: str
    total: int = 0
    steps: int = 0
    heart_rate: int = 0
    sleep: int = 0
    pending: int = 0


class DiaryEntry(BaseModel):
    """A nullable legacy projection alongside versioned observations."""

    id: UUID
    client_event_id: UUID | None
    schema_version: int
    questionnaire_version: str | None
    observed_at: AwareDatetime
    answered_at: AwareDatetime | None
    received_at: AwareDatetime
    time_zone: str | None
    source: Source | None
    prompt_id: UUID | None
    clock_quality: Clock | None
    revision: int
    revised_at: AwareDatetime | None
    pleasantness: Rating | None
    activation: Rating | None
    energy: Rating | None
    stress: Rating | None
    emotions: list[str]
    activity: str | None
    social: str | None
    location: str | None
    note: str | None
    label_category_key: str | None
    label_emotion: str | None
    complete: bool
    eligibility: Literal["unevaluated", "incomplete", "retrospective", "legacy"]

    @field_validator("observed_at", "answered_at", "received_at", "revised_at")
    @classmethod
    def as_utc(cls, value: datetime | None) -> datetime | None:
        # PostgreSQL renders timestamptz in its session zone. Serialize the same
        # instant on the initial write and subsequent reads, keeping time_zone intact.
        return value.astimezone(UTC) if value is not None else None
