from __future__ import annotations

import math
import statistics
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from app.services.features.windows import completed_window, in_window

MISSING_SIGNAL_MARKER = "__missing"


def add_note(notes: list[str], note: str) -> None:
    if note not in notes:
        notes.append(note)


def is_missing_blob(blob: dict[str, Any] | None) -> bool:
    if not isinstance(blob, Mapping):
        return True
    return bool(blob.get(MISSING_SIGNAL_MARKER, False))


def blob_payload(blob: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(blob, Mapping):
        return {}
    payload = blob.get("payload")
    if isinstance(payload, Mapping):
        return dict(payload)
    return {}


def blob_reason(blob: dict[str, Any] | None) -> str | None:
    if not isinstance(blob, Mapping):
        return None
    reason = blob.get("reason")
    if isinstance(reason, str):
        normalized = reason.strip()
        return normalized or None
    return None


def extract_first_nested_dict(
    *,
    payload: dict[str, Any],
    list_key: str,
    value_key: str,
) -> dict[str, Any]:
    entries = payload.get(list_key)
    if not isinstance(entries, list):
        return {}
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        value = entry.get(value_key)
        if isinstance(value, Mapping):
            return dict(value)
    return {}


def get_nested(source: Any, *keys: str) -> Any:
    current = source
    for key in keys:
        if not isinstance(current, Mapping):
            return None
        current = current.get(key)
    return current


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int | None:
    parsed = to_float(value)
    if parsed is None:
        return None
    return int(parsed)


def to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
    return None


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized_value = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized_value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def sum_non_null(values: list[float | int | None]) -> float | int | None:
    numeric_values = [value for value in values if value is not None]
    if not numeric_values:
        return None
    if all(isinstance(value, int) for value in numeric_values):
        return int(sum(numeric_values))
    return float(sum(float(value) for value in numeric_values))


MINUTE = timedelta(minutes=1)


def _instant(raw: Any, anchor: datetime, day: str | None = None) -> datetime | None:
    """Local clocks refer to the requested Fitbit day, never the last occurrence before now."""
    if not isinstance(raw, str):
        return None
    try:
        if "T" in raw or " " in raw:
            stamp = datetime.fromisoformat(raw)
        else:
            if raw[2:3] != ":":
                return None
            local_day = anchor.date() if day is None else date.fromisoformat(day)
            stamp = datetime.combine(local_day, time.fromisoformat(raw))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=anchor.tzinfo)
            # A missing or repeated wall minute has no unique UTC instant without an offset.
            if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
                return None
        return stamp.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def eligible_minutes(
    dataset: list[Any], anchor: datetime, day: str | None = None
) -> dict[datetime, Any]:
    """Legacy 1-minute bins. Only V2's stored readings provide verified receipt history."""
    cutoff = anchor.astimezone(UTC)
    _, end = completed_window(anchor, 1)
    rows: dict[datetime, Any] = {}
    for point in dataset:
        if not isinstance(point, Mapping):
            continue
        raw = point.get("start_at", point.get("time", point.get("minute")))
        local_day = point.get("dateTime", day)
        start = _instant(raw, anchor, local_day)
        if start is None or start.second or start.microsecond or start >= end:
            continue
        if "end_at" in point and _instant(point["end_at"], anchor, local_day) != start + MINUTE:
            continue
        if "available_at" in point:
            received = _instant(point["available_at"], anchor, local_day)
            if received is None or not start + MINUTE <= received <= cutoff:
                continue
        value = point.get("value", point)
        if isinstance(value, bool):
            continue
        # Without revision IDs, conflicting copies cannot be resolved by list order.
        rows[start] = value if rows.get(start, value) == value else None
    return dict(sorted(rows.items()))


@dataclass(frozen=True)
class MinuteSeries:
    """Sparse, ordered UTC buckets for the retired one-minute Fitbit format."""

    anchor: datetime
    data: dict[datetime, float]

    def window(self, minutes: int, *, skip: int = 0) -> MinuteSeries:
        start, end = completed_window(self.anchor, minutes)
        end -= skip * MINUTE
        return MinuteSeries(
            self.anchor,
            {t: v for t, v in self.data.items() if in_window(t, t + MINUTE, start, end)},
        )

    def total(self) -> float | None:
        return sum(self.data.values()) if self.data else None

    def slope(self) -> float | None:
        if len(self.data) < 2:
            return None
        start = next(iter(self.data))
        times = [(at - start) / MINUTE for at in self.data]
        return statistics.linear_regression(times, list(self.data.values())).slope

    def zero_streak(self) -> int | None:
        if not self.data:
            return None
        previous = None
        current = longest = 0
        for at, value in self.data.items():
            if previous is None or at - previous != MINUTE:
                current = 0
            current = current + 1 if value == 0 else 0
            longest = max(longest, current)
            previous = at
        return longest

    def peak_sum(self, minutes: int) -> float | None:
        peaks = []
        for t in self.data:
            window = (t - i * MINUTE for i in range(minutes))
            peaks.append(sum(self.data[at] for at in window if at in self.data))
        return max(peaks, default=None)


def extract_intraday_series(
    *, blob: dict[str, Any] | None, dataset_key: str, anchor: datetime
) -> MinuteSeries:
    payload = blob_payload(blob)
    parent = payload.get(dataset_key)
    if is_missing_blob(blob) or not isinstance(parent, Mapping):
        return MinuteSeries(anchor, {})
    dataset = parent.get("dataset")
    if not isinstance(dataset, list) or parent.get("datasetInterval", 1) != 1:
        return MinuteSeries(anchor, {})
    if parent.get("datasetType", "minute") != "minute":
        return MinuteSeries(anchor, {})
    day = parent.get("dateTime")
    summary = payload.get(dataset_key.removesuffix("-intraday"))
    if day is None and isinstance(summary, list) and summary and isinstance(summary[0], Mapping):
        day = summary[0].get("dateTime")
    data = {}
    for at, raw in eligible_minutes(dataset, anchor, day).items():
        value = to_float(raw)
        if value is not None and math.isfinite(value) and value >= 0:
            data[at] = value
    return MinuteSeries(anchor, data)


def stddev(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    try:
        return float(statistics.pstdev(values))
    except statistics.StatisticsError:
        return None
