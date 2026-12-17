"""The stored wearable contract. Only SensorPredictors crosses into a model."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_serializer,
    model_validator,
)

from app.schemas.diary import CheckIn
from app.schemas.prompts import Instant
from app.schemas.wearable import Identifier, MissingReason

VERSION = "diary-window-v3"
COMPLETION_VERSION = "diary-completed-v1"
COMPLETION_WINDOW = timedelta(hours=24)
WINDOW_MINUTES = 30
MIN_OBSERVED = 24
MAX_AGE = timedelta(minutes=5)

Number = Annotated[float, Field(strict=True, ge=0)]
Omission = Literal[
    MissingReason,
    "unsupported_interval",
    "conflicting_samples",
    "insufficient_coverage",
]


class _Contract(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", allow_inf_nan=False, hide_input_in_errors=True
    )


class SensorPredictors(_Contract):
    steps_per_observed_minute: Number | None = None
    mean_heart_rate_bpm: Number | None = None
    sleep_minutes: Number | None = None

    @property
    def empty(self) -> bool:
        return not self.model_dump(exclude_none=True)


def minute_omission(count: int, latest: datetime, cutoff: datetime) -> Omission | None:
    if cutoff - latest > MAX_AGE:
        return "stale"
    if count < MIN_OBSERVED:
        return "insufficient_coverage"
    return None


def completion_as_of(observed_at: datetime, availability_cutoff: datetime) -> datetime:
    """Check elapsed time in UTC, including across a change of local offset."""
    if observed_at.utcoffset() is None or availability_cutoff.utcoffset() is None:
        raise ValueError("Use offset-aware observation and availability cutoffs.")
    as_of = availability_cutoff.astimezone(UTC)
    if not timedelta(0) <= as_of - observed_at.astimezone(UTC) <= COMPLETION_WINDOW:
        raise ValueError("Availability cutoff outside the completion window.")
    return as_of


class _Signal(_Contract):
    source: Identifier | None
    value: Number | None
    coverage: Annotated[Number, Field(le=1)]
    latest_at: Instant | None
    available_at: Instant | None
    missing_reason: Omission | None

    def check_times(self, availability_cutoff: datetime) -> None:
        if self.available_at is not None and self.available_at > availability_cutoff:
            raise ValueError("Signal arrived after the snapshot's availability cutoff.")
        if self.value is None:
            if self.missing_reason is None or self.latest_at is not None or self.coverage:
                raise ValueError("Missing measurements require a reason and zero coverage.")
        elif (
            not self.source
            or self.latest_at is None
            or self.available_at is None
            or self.latest_at > self.available_at
        ):
            raise ValueError("Measured signals require a source and ordered timestamps.")


class MinuteSignal(_Signal):
    unit: Literal["bpm", "steps"]
    observed_minutes: Annotated[StrictInt, Field(ge=0, le=WINDOW_MINUTES)]

    def check_window(
        self, start: datetime, end: datetime, cutoff: datetime, availability_cutoff: datetime
    ) -> None:
        self.check_times(availability_cutoff)
        if self.coverage != self.observed_minutes / WINDOW_MINUTES:
            raise ValueError("Minute coverage does not match the count.")
        if self.latest_at is None:
            return
        if not start <= self.latest_at <= end or not self.observed_minutes:
            raise ValueError("Measurement falls outside the completed window.")
        if self.missing_reason != minute_omission(self.observed_minutes, self.latest_at, cutoff):
            raise ValueError("Minute eligibility disagrees with coverage or freshness.")


class Bedtime(_Contract):
    window_nights: Literal[7]
    valid_nights: Annotated[StrictInt, Field(ge=0, le=7)]
    minimum_nights: Literal[2]
    stddev_minutes: Number | None
    missing_reason: Literal["insufficient_nights"] | None


class SleepSignal(_Signal):
    unit: Literal["minutes"]
    wake_date: date | None
    time_zone: Annotated[str, AfterValidator(CheckIn.valid_zone)] | None
    bedtime: Bedtime

    def check_window(self, cutoff: datetime, availability_cutoff: datetime) -> None:
        self.check_times(availability_cutoff)
        if self.value is not None and (
            self.value <= 0
            or self.coverage != 1
            or self.missing_reason is not None
            or self.latest_at is None
            or not cutoff - timedelta(days=1) < self.latest_at <= cutoff
            or self.time_zone is None
            or self.wake_date is None
        ):
            raise ValueError("Sleep requires a completed main session in the last 24 hours.")


class Signals(_Contract):
    steps: MinuteSignal
    heart_rate: MinuteSignal
    sleep: SleepSignal

    def vector(self) -> SensorPredictors:
        # Deliberately name each input. No metadata or arbitrary JSON is iterated.
        return SensorPredictors(
            steps_per_observed_minute=(
                self.steps.value / self.steps.observed_minutes
                if self.steps.missing_reason is None
                and self.steps.value is not None
                and self.steps.observed_minutes
                else None
            ),
            mean_heart_rate_bpm=(
                self.heart_rate.value if self.heart_rate.missing_reason is None else None
            ),
            sleep_minutes=self.sleep.value if self.sleep.missing_reason is None else None,
        )


class _Snapshot(_Contract):
    extractor_version: Literal["diary-window-v3"]
    cutoff: Instant
    window_start: Instant
    window_end: Instant
    signals: Signals
    predictors: SensorPredictors
    # Neither successful extraction nor sensor support establishes study eligibility.
    analysis_eligible: StrictBool | None
    missing_reason: Literal["no_measurements"] | None = None
    ineligibility_reason: Literal["retrospective", "no_usable_signals"] | None = None

    @field_serializer("predictors")
    def _numeric_only(self, value: SensorPredictors) -> dict[str, float]:
        return value.model_dump(exclude_none=True)

    def _consistent(self, availability_cutoff: datetime) -> Self:
        end = self.cutoff.replace(second=0, microsecond=0)
        if self.window_end != end or self.window_start != end - timedelta(minutes=WINDOW_MINUTES):
            raise ValueError("Unexpected observation window.")
        s = self.signals
        if s.steps.unit != "steps" or s.heart_rate.unit != "bpm":
            raise ValueError("Signal units do not match the definition.")
        for signal in (s.steps, s.heart_rate):
            signal.check_window(
                self.window_start, self.window_end, self.cutoff, availability_cutoff
            )
        s.sleep.check_window(self.cutoff, availability_cutoff)
        empty = all(item.value is None for item in (s.steps, s.heart_rate, s.sleep))
        if empty != (self.missing_reason == "no_measurements"):
            raise ValueError("Inconsistent missing-data status.")
        recalled = self.ineligibility_reason == "retrospective"
        expected = SensorPredictors() if recalled else s.vector()
        if self.predictors != expected:
            raise ValueError("Predictors must agree with the verified signal summaries.")
        if expected.empty:
            if self.analysis_eligible is not False or not self.ineligibility_reason:
                raise ValueError("An empty predictor vector must be explicitly ineligible.")
        elif self.analysis_eligible is not None or self.ineligibility_reason:
            raise ValueError("Study eligibility must be assessed separately.")
        return self

    def check_observation(self, cutoff: datetime, retrospective: bool) -> None:
        if self.cutoff != cutoff or retrospective != (self.ineligibility_reason == "retrospective"):
            raise ValueError("Snapshot does not match this observation.")


class PredictorSnapshot(_Snapshot):
    """The prospective vector is restricted to knowledge at observation start."""

    @model_validator(mode="after")
    def consistent(self) -> Self:
        return self._consistent(self.cutoff)


class CompletedPredictorSnapshot(_Snapshot):
    """A distinct contract so a later view cannot validate as a prospective one."""

    completion_version: Literal["diary-completed-v1"]
    availability_cutoff: Instant

    @model_validator(mode="after")
    def consistent(self) -> Self:
        return self._consistent(completion_as_of(self.cutoff, self.availability_cutoff))
