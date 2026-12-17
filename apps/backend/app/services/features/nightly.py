"""Select completed main sessions after the reader has resolved source revisions."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from statistics import pstdev
from typing import Generic, TypeVar

T = TypeVar("T")
NIGHTS = 7
MIN_BEDTIMES = 2


@dataclass(frozen=True)
class SleepSession(Generic[T]):
    # Keep each endpoint in its original local time for the wake date and bedtime.
    start_at: datetime
    end_at: datetime
    available_at: datetime
    minutes: float
    source: str
    record_id: str
    detail: T

    def eligible(self, cutoff: datetime, availability_cutoff: datetime) -> bool:
        if any(t.utcoffset() is None for t in (self.start_at, self.end_at, self.available_at)):
            return False
        end = self.end_at.astimezone(UTC)
        elapsed = end - self.start_at.astimezone(UTC)
        return (
            end <= cutoff
            and end <= self.available_at.astimezone(UTC) <= availability_cutoff
            and isfinite(self.minutes)
            and 0 < self.minutes * 60 <= elapsed.total_seconds()
        )


@dataclass(frozen=True)
class SleepSelection(Generic[T]):
    current: SleepSession[T] | None
    nights: tuple[SleepSession[T], ...]

    @property
    def bedtime_sd_minutes(self) -> float | None:
        if len(self.nights) < MIN_BEDTIMES:
            return None
        # Noon is the fixed day boundary so 23:50 and 00:10 are 20 minutes apart.
        return pstdev(
            ((night.start_at.hour - 12) % 24) * 60 + night.start_at.minute for night in self.nights
        )


def select_sleep(
    sessions: Iterable[SleepSession[T]],
    cutoff: datetime,
    *,
    availability_cutoff: datetime | None = None,
) -> SleepSelection[T]:
    """Use the latest UTC end, breaking ties by ascending source and record ID."""
    as_of = availability_cutoff or cutoff
    if cutoff.utcoffset() is None or as_of.utcoffset() is None:
        raise ValueError("Use an offset-aware cutoff.")
    cutoff = cutoff.astimezone(UTC)
    as_of = as_of.astimezone(UTC)
    by_date: dict[date, SleepSession[T]] = {}
    for session in sorted(
        (s for s in sessions if s.eligible(cutoff, as_of)),
        key=lambda s: (cutoff - s.end_at.astimezone(UTC), s.source, s.record_id),
    ):
        by_date.setdefault(session.end_at.date(), session)
    if not by_date:
        return SleepSelection(None, ())

    latest = next(iter(by_date.values()))
    current = latest if latest.end_at.astimezone(UTC) > cutoff - timedelta(days=1) else None
    # A missing night never extends the descriptive window or revives an old duration.
    last_date = current.end_at.date() if current else cutoff.astimezone(latest.end_at.tzinfo).date()
    nights = tuple(s for day, s in by_date.items() if 0 <= (last_date - day).days < NIGHTS)
    return SleepSelection(current, nights)
