"""Consent, schedule and minimal private measurements for the excluded pilot."""

from datetime import date
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.schemas.diary import CheckIn, Rating
from app.schemas.prompts import Window

ClockTime = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
PilotState = Literal["scheduled", "active", "finished", "stopped"]


def _affirm(value: bool) -> bool:
    if not value:
        raise ValueError("Explicit opt-in and three enabled windows are required.")
    return value


OptIn = Annotated[StrictBool, AfterValidator(_affirm)]


class WakingWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: OptIn
    start: ClockTime
    end: ClockTime


class PilotPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: OptIn
    seed: UUID
    quiet_start: ClockTime = Field(alias="quietStart")
    quiet_end: ClockTime = Field(alias="quietEnd")
    windows: tuple[WakingWindow, WakingWindow, WakingWindow]

    def allows(self, window: int, minute: str) -> bool:
        slot = self.windows[window - 1]
        start, end = self.quiet_start, self.quiet_end
        quiet = start <= minute < end if start < end else minute >= start or minute < end
        return slot.start <= minute < slot.end and not quiet

    @model_validator(mode="after")
    def valid_windows(self) -> Self:
        previous = "00:00"
        for w in sorted(self.windows, key=lambda item: item.start):
            if w.start < previous or w.start >= w.end:
                raise ValueError("Use three non-overlapping same-day windows.")
            previous = w.end
        if self.quiet_start == self.quiet_end or any(
            not self.allows(i, max(w.start, self.quiet_end)) and not self.allows(i, w.start)
            for i, w in enumerate(self.windows, 1)
        ):
            raise ValueError("Each window needs time outside quiet hours.")
        return self


class StartPilot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consent: OptIn
    device_id: UUID
    time_zone: Annotated[str, Field(max_length=100), AfterValidator(CheckIn.valid_zone)]
    questionnaire_version: Literal["v1"]
    preferences: PilotPreferences


class PilotStatus(BaseModel):
    id: UUID
    status: PilotState
    first_day: date
    last_day: date
    time_zone: str
    questionnaire_version: str
    elapsed_days: int


class PilotRatings(BaseModel):
    pleasantness: Rating
    activation: Rating
    energy: Rating
    stress: Rating


class PilotObservation(BaseModel):
    day: int = Field(ge=1, le=14)
    window: Window
    status: Literal["pending", "completed", "late", "skipped", "expired", "incomplete"]
    delivered: bool
    timely: bool
    time_to_start_seconds: float | None
    delivery_to_start_seconds: float | None
    completion_seconds: float | None
    ratings: PilotRatings | None


class PilotExport(BaseModel):
    format: Literal["measurement-pilot-v1"] = "measurement-pilot-v1"
    protocol_version: str
    questionnaire_version: str
    questionnaire_sha256: str
    status: Literal["scheduled", "active", "finished"]
    elapsed_days: int
    schedule_deviations: int
    rows: list[PilotObservation]
