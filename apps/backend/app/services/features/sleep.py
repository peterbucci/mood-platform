from __future__ import annotations

import json
import statistics
from collections.abc import Iterator, Mapping
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.services.features.nightly import SleepSelection, SleepSession, select_sleep
from app.services.features.shared import (
    add_note,
    blob_payload,
    get_nested,
    is_missing_blob,
    to_float,
)

LegacySleep = SleepSelection[Mapping[str, Any]]


def _local_time(value: Any, anchor: datetime) -> datetime | None:
    if not isinstance(value, str) or not ("T" in value or " " in value):
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=anchor.tzinfo)
            # A repeated or nonexistent wall time cannot identify a single instant.
            if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
                return None
        elif isinstance(anchor.tzinfo, ZoneInfo):
            stamp = stamp.astimezone(anchor.tzinfo)
        return stamp
    except (ValueError, OverflowError):
        return None


def _sessions(
    blob: dict[str, Any] | None, anchor: datetime
) -> Iterator[SleepSession[Mapping[str, Any]]]:
    entries = blob_payload(blob).get("sleep")
    if is_missing_blob(blob) or not isinstance(entries, list):
        return
    for entry in entries:
        if not isinstance(entry, Mapping) or entry.get("isMainSleep") is not True:
            continue
        start = _local_time(entry.get("startTime"), anchor)
        end = _local_time(entry.get("endTime"), anchor)
        minutes = to_float(entry.get("minutesAsleep"))
        # Retired Fitbit descriptions usually have no receipt history.
        available = end
        if "available_at" in entry or "availableAt" in entry:
            available = _local_time(entry.get("available_at", entry.get("availableAt")), anchor)
        if start is None or end is None or available is None or minutes is None:
            continue
        log_id = entry.get("logId")
        if log_id is None:
            log_id = json.dumps(entry, sort_keys=True, default=str)
        yield SleepSession(
            start_at=start,
            end_at=end,
            available_at=available,
            minutes=minutes,
            source="fitbit",
            record_id=str(log_id),
            detail=entry,
        )


def select_legacy_sleep(
    *,
    sleep_blob: dict[str, Any] | None,
    sleep_range_blob: dict[str, Any] | None,
    anchor: datetime,
) -> LegacySleep:
    sessions = (
        session for blob in (sleep_blob, sleep_range_blob) for session in _sessions(blob, anchor)
    )
    return select_sleep(sessions, anchor)


def derive_sleep_metrics(
    *, selection: LegacySleep, notes: list[str]
) -> dict[str, float | int | None]:
    derived: dict[str, float | int | None] = {"sleepValidNights7d": len(selection.nights)}
    current = selection.current
    if current is None:
        add_note(notes, "missing_sleep")
    else:
        primary_sleep = current.detail
        derived["sleepDurationLastNightHrs"] = round(current.minutes / 60.0, 3)
        derived["sleepEfficiency"] = to_float(primary_sleep.get("efficiency"))
        levels_summary = get_nested(primary_sleep, "levels", "summary")
        awake_minutes = to_float(primary_sleep.get("minutesAwake"))
        if awake_minutes is None:
            awake_minutes = to_float(get_nested(levels_summary, "wake", "minutes"))
        if awake_minutes is not None and awake_minutes > 0:
            derived["wasoMinutes"] = awake_minutes
        deep_minutes = to_float(get_nested(levels_summary, "deep", "minutes"))
        rem_minutes = to_float(get_nested(levels_summary, "rem", "minutes"))
        if rem_minutes is not None:
            derived["remRatio"] = rem_minutes / current.minutes
        if deep_minutes is not None:
            derived["deepRatio"] = deep_minutes / current.minutes
        derived["sleepOnsetLocalHour"] = current.start_at.hour
        derived["wakeTimeLocalHour"] = current.end_at.hour

        total_window_minutes = current.minutes + (awake_minutes or 0.0)
        if awake_minutes is not None and awake_minutes > 0 and total_window_minutes > 0:
            fragmentation_ratio = awake_minutes / total_window_minutes
            derived["sleepFragmentationScore"] = min(1.0, max(0.0, fragmentation_ratio))
        elif awake_minutes is None or total_window_minutes <= 0:
            add_note(notes, "missing_sleep_fragmentation_detail")

    spread = selection.bedtime_sd_minutes
    if spread is not None:
        derived["bedtimeStdDev7d"] = spread / 60.0
    if selection.nights:
        avg_sleep = statistics.mean(night.minutes for night in selection.nights) / 60.0
        derived["sleepDebtHrs"] = max(0.0, 8.0 - avg_sleep)
    else:
        add_note(notes, "missing_sleep_range")

    return derived
