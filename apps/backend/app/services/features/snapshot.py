"""Current-state inputs from stored, revision-resolved wearable records only."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import fsum
from statistics import fmean
from typing import TYPE_CHECKING
from uuid import UUID
from zoneinfo import ZoneInfo

from app.schemas.predictors import (
    VERSION,
    WINDOW_MINUTES,
    PredictorSnapshot,
    SensorPredictors,
    Signals,
    minute_omission,
)
from app.schemas.wearable import UNITS, Signal, WearableQuery, WearableReading
from app.services.features.nightly import MIN_BEDTIMES, NIGHTS, SleepSession, select_sleep
from app.services.features.windows import completed_window, in_window

if TYPE_CHECKING:
    from app.repositories.diary_repository import DiaryRepository
    from app.services.fitbit_data_client import WearableReader

MINUTE_VERSION = "diary-window-v1"
SLEEP_VERSION = "diary-window-v2"
SUPPORTED_VERSIONS = frozenset({MINUTE_VERSION, SLEEP_VERSION, VERSION})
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
    missing_available_at: datetime | None = None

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
    missing_row = None
    missing = "absent"
    for row in sorted(rows, key=lambda item: (item.start_at, item.identity)):
        minute = row.start_at.replace(second=0, microsecond=0)
        if row.value is None:
            missing_row = row
            missing = row.missing_reason or "absent"
        elif row.end_at is not None and (row.start_at != minute or row.end_at != minute + MINUTE):
            # A daily total or a partial bucket cannot stand in for a measured minute.
            missing_row = row
            missing = "unsupported_interval"
        else:
            grouped[row.source, minute].append(row)

    # Never add overlapping devices together. Resolve ties by recency, then source ID.
    by_source: dict[str, list[_Minute]] = defaultdict(list)
    for (source, _), group in sorted(grouped.items()):
        sample = _minute(signal, group)
        if sample is None:
            missing_row = max(group, key=lambda r: r.available_at)
            missing = "conflicting_samples"
        else:
            by_source[source].append(sample)
    if not by_source:
        return _Window(
            missing_row.source if missing_row else None,
            [],
            missing,
            missing_row.available_at if missing_row else None,
        )

    def rank(key: str) -> tuple[bool, int, datetime]:
        minutes = by_source[key]
        latest = minutes[-1].latest_at
        usable = minute_omission(len(minutes), latest, cutoff) is None
        return usable, len(minutes), latest

    source = max(by_source, key=rank)
    minutes = by_source[source]
    reason = minute_omission(len(minutes), minutes[-1].latest_at, cutoff)
    return _Window(source, minutes, reason)


def _sleep(
    reader: "WearableReader", subject_id: str, cutoff: datetime
) -> tuple[dict[str, object], float | None]:
    # Allow one day for the last wake and two for differences in local UTC offsets.
    # Filter by wake date after reading. Sleep uses the exact cutoff, even mid-minute.
    query = WearableQuery(
        subject_id=subject_id,
        signals=frozenset({"sleep"}),
        start=cutoff - timedelta(days=NIGHTS + 3),
        end=cutoff,
        as_of=cutoff,
    )
    sessions = []
    missing: WearableReading | None = None
    for row in reader.read(query):
        if row.subject_id != subject_id or row.signal != "sleep" or row.available_at > cutoff:
            continue
        if row.value is None:
            if (row.end_at or row.start_at) > cutoff - timedelta(days=1) and (
                missing is None
                or (row.available_at, row.identity) > (missing.available_at, missing.identity)
            ):
                missing = row
            continue
        if not row.is_main_sleep or row.end_at is None:
            continue
        zone = ZoneInfo(row.time_zone)
        sessions.append(
            SleepSession(
                start_at=row.start_at.astimezone(zone),
                end_at=row.end_at.astimezone(zone),
                available_at=row.available_at,
                minutes=row.value,
                source=row.source,
                record_id=row.record_id,
                detail=row,
            )
        )
    selection = select_sleep(sessions, cutoff)
    current = selection.current
    record = current.detail if current else missing
    minutes = current.minutes if current else None
    spread = selection.bedtime_sd_minutes
    return {
        "source": record.source if record else None,
        "unit": UNITS["sleep"],
        "value": minutes,
        "latest_at": _iso(current.end_at.astimezone(UTC)) if current else None,
        "available_at": _iso(record.available_at) if record else None,
        "wake_date": current.end_at.date().isoformat() if current else None,
        "time_zone": record.time_zone if record else None,
        "missing_reason": record.missing_reason if record else "absent",
        "bedtime": {
            "window_nights": NIGHTS,
            "valid_nights": len(selection.nights),
            "minimum_nights": MIN_BEDTIMES,
            "stddev_minutes": spread,
            "missing_reason": "insufficient_nights" if spread is None else None,
        },
    }, minutes


def build_snapshot(
    reader: "WearableReader", *, subject_id: str, observed_at: datetime, version: str = VERSION
) -> dict[str, object]:
    if version not in SUPPORTED_VERSIONS:
        raise ValueError("Unknown stored-reading extractor version.")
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
        if version == VERSION and window.missing_available_at is not None:
            signals[signal]["available_at"] = _iso(window.missing_available_at)
        if version != VERSION and window.missing_reason is None:
            # Preserve the earlier definitions for historical replay only.
            name = "steps_per_observed_minute" if signal == "steps" else "mean_heart_rate_bpm"
            predictors[name] = fmean(m.value for m in window.minutes)

    if version != MINUTE_VERSION:
        signals["sleep"], minutes = _sleep(reader, subject_id, cutoff)
        if version == VERSION:
            signals["sleep"]["coverage"] = float(minutes is not None)
        elif minutes is not None:
            predictors["sleep_minutes"] = minutes

    data: dict[str, object] = {
        "extractor_version": version,
        "cutoff": _iso(cutoff),
        "window_start": _iso(start),
        "window_end": _iso(end),
        "signals": signals,
        "predictors": predictors,
    }
    if not any(summary["value"] is not None for summary in signals.values()):
        data.update(analysis_eligible=False, missing_reason="no_measurements")
    if version != VERSION:
        return data
    summaries = Signals.model_validate(signals)
    vector = summaries.vector()
    data.update(signals=summaries, predictors=vector, analysis_eligible=None)
    if vector.empty:
        data.update(analysis_eligible=False, ineligibility_reason="no_usable_signals")
    return PredictorSnapshot.model_validate(data).model_dump(mode="json", exclude_unset=True)


def predictors_for_entry(repo: "DiaryRepository", entry_id: UUID) -> SensorPredictors:
    """Read one compatible vector. Never fall back to flattening a legacy feature."""
    row = repo.completed_snapshot(entry_id, VERSION)
    if row is None:
        raise ValueError("A completed current-version extraction is required.")
    cutoff, retrospective, data = row
    snapshot = PredictorSnapshot.model_validate(data)
    snapshot.check_observation(cutoff, retrospective)
    return snapshot.predictors
