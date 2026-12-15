"""Current-state inputs from stored, revision-resolved wearable records only."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import fsum
from statistics import fmean
from typing import TYPE_CHECKING

from app.schemas.wearable import UNITS, Signal, WearableQuery, WearableReading
from app.services.features.windows import completed_window, in_window

if TYPE_CHECKING:
    from app.services.fitbit_data_client import WearableReader

VERSION = "diary-window-v1"
WINDOW_MINUTES = 30
MIN_OBSERVED = 24
MAX_AGE = timedelta(minutes=5)
MINUTE = timedelta(minutes=1)


def _iso(instant: datetime) -> str:
    return instant.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class _Minute:
    value: float
    latest_at: datetime
    available_at: datetime


def _minute(signal: Signal, rows: list[WearableReading]) -> _Minute | None:
    # Prefer a complete bucket over its constituent samples. Identical source
    # intervals can arrive under different record IDs. Never count both.
    buckets = [row for row in rows if row.end_at is not None]
    samples: dict[datetime, float] = {}
    arrivals: dict[datetime, datetime] = {}
    for row in buckets or rows:
        assert row.value is not None
        instant = row.end_at or row.start_at
        if instant in samples and samples[instant] != row.value:
            return None  # conflicting copies with no authoritative revision
        samples[instant] = row.value
        arrivals[instant] = min(arrivals.get(instant, row.available_at), row.available_at)
    combine = fsum if signal == "steps" else fmean
    return _Minute(combine(samples.values()), max(samples), max(arrivals.values()))


@dataclass(frozen=True)
class _Window:
    source: str | None
    minutes: list[_Minute]
    missing_reason: str | None

    def summary(self, signal: Signal) -> dict[str, object]:
        combine = fsum if signal == "steps" else fmean
        return {
            "source": self.source,
            "unit": UNITS[signal],
            "value": combine(m.value for m in self.minutes) if self.minutes else None,
            "observed_minutes": len(self.minutes),
            "coverage": len(self.minutes) / WINDOW_MINUTES,
            "latest_at": _iso(max(m.latest_at for m in self.minutes)) if self.minutes else None,
            "available_at": _iso(max(m.available_at for m in self.minutes))
            if self.minutes
            else None,
            "missing_reason": self.missing_reason,
        }


def _window(signal: Signal, rows: list[WearableReading], cutoff: datetime) -> _Window:
    grouped: dict[tuple[str, datetime], list[WearableReading]] = defaultdict(list)
    missing_source = None
    missing = "absent"
    for row in sorted(rows, key=lambda item: (item.start_at, item.identity)):
        minute = row.start_at.replace(second=0, microsecond=0)
        if row.value is None:
            missing_source = row.source
            missing = row.missing_reason or "absent"
        elif row.end_at is not None and (row.start_at != minute or row.end_at != minute + MINUTE):
            # A daily total or a partial bucket cannot stand in for a measured minute.
            missing_source = row.source
            missing = "unsupported_interval"
        else:
            grouped[row.source, minute].append(row)

    # Never add overlapping devices together. Resolve ties by recency, then source ID.
    by_source: dict[str, list[_Minute]] = defaultdict(list)
    for (source, _), group in sorted(grouped.items()):
        sample = _minute(signal, group)
        if sample is None:
            missing_source = source
            missing = "conflicting_samples"
        else:
            by_source[source].append(sample)
    if not by_source:
        return _Window(missing_source, [], missing)

    def rank(key: str) -> tuple[bool, int, datetime]:
        minutes = by_source[key]
        latest = minutes[-1].latest_at
        usable = len(minutes) >= MIN_OBSERVED and cutoff - latest <= MAX_AGE
        return usable, len(minutes), latest

    source = max(by_source, key=rank)
    minutes = by_source[source]
    reason = None
    if cutoff - minutes[-1].latest_at > MAX_AGE:
        reason = "stale"
    elif len(minutes) < MIN_OBSERVED:
        reason = "insufficient_coverage"
    return _Window(source, minutes, reason)


def build_snapshot(
    reader: "WearableReader", *, subject_id: str, observed_at: datetime
) -> dict[str, object]:
    start, end = completed_window(observed_at, WINDOW_MINUTES)
    cutoff = observed_at.astimezone(UTC)
    query = WearableQuery(
        subject_id=subject_id,
        signals=frozenset({"steps", "heart_rate"}),
        start=start,
        end=end,
        as_of=cutoff,
    )
    selected: dict[Signal, list[WearableReading]] = {"steps": [], "heart_rate": []}
    for row in reader.read(query):
        if (
            row.subject_id == subject_id
            and row.signal in selected
            and row.available_at <= cutoff
            and in_window(row.start_at, row.end_at, start, end)
        ):
            selected[row.signal].append(row)
    signals = {}
    predictors = {}
    for signal, rows in selected.items():
        window = _window(signal, rows, cutoff)
        signals[signal] = window.summary(signal)
        if window.missing_reason is None:
            # Only these tested numeric inputs can enter the predictor vector.
            name = "steps_per_observed_minute" if signal == "steps" else "mean_heart_rate_bpm"
            predictors[name] = fmean(m.value for m in window.minutes)

    data: dict[str, object] = {
        "extractor_version": VERSION,
        "cutoff": _iso(cutoff),
        "window_start": _iso(start),
        "window_end": _iso(end),
        "signals": signals,
        "predictors": predictors,
    }
    if not any(summary["observed_minutes"] for summary in signals.values()):
        data.update(analysis_eligible=False, missing_reason="no_measurements")
    return data
