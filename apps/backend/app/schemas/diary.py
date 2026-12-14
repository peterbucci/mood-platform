"""Version-one write contract. Keep the original /moods payload separately compatible."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

Rating = Annotated[StrictInt, Field(ge=1, le=7)]
Emotion = Literal[
    "Happy",
    "Excited",
    "Motivated",
    "Cheerful",
    "Calm",
    "Relaxed",
    "Content",
    "Peaceful",
    "Stressed",
    "Anxious",
    "Overwhelmed",
    "Nervous",
    "Tired",
    "Sad",
    "Low",
    "Drained",
]
Source = Literal["personal", "prompt", "retrospective"]
Clock = Literal["unknown", "trusted", "suspect"]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Answers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pleasantness: Rating | None = None
    activation: Rating | None = None
    energy: Rating | None = None
    stress: Rating | None = None
    emotions: list[Emotion] = Field(default_factory=list)
    activity: Literal["work", "study", "exercise", "travel", "meal", "rest", "other"] | None = None
    social: Literal["alone", "family", "friends", "colleagues", "others"] | None = None
    location: Literal["home", "work", "school", "outdoors", "transit", "other"] | None = None
    note: Note | None = None

    @field_validator("note")
    @classmethod
    def storable_note(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("Notes cannot contain a null character.")
        return value

    @field_validator("emotions")
    @classmethod
    def distinct_emotions(cls, value: list[Emotion]) -> list[Emotion]:
        if len(value) != len(set(value)):
            raise ValueError("Each emotion may be selected only once.")
        return sorted(value)

    @property
    def complete(self) -> bool:
        return None not in (self.pleasantness, self.activation, self.energy, self.stress)


class CheckIn(Answers):
    questionnaire_version: Literal["v1"]
    client_event_id: UUID
    observed_at: AwareDatetime
    answered_at: AwareDatetime
    time_zone: str = Field(min_length=1, max_length=100)
    source: Source
    prompt_id: UUID | None = None
    clock_quality: Clock = "unknown"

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
        if self.source == "prompt" and not self.complete:
            raise ValueError("Complete all four ratings or skip the prompt.")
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


class DiaryEntry(BaseModel):
    """A nullable legacy projection alongside explicit v1 observations."""

    id: UUID
    client_event_id: UUID | None
    schema_version: int
    questionnaire_version: str | None
    observed_at: datetime
    answered_at: datetime | None
    received_at: datetime
    time_zone: str | None
    source: Source | None
    prompt_id: UUID | None
    clock_quality: Clock | None
    revision: int
    revised_at: datetime | None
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
