from __future__ import annotations

import statistics
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from app.services.features.shared import (
    add_note,
    blob_payload,
    extract_intraday_series,
    stddev,
    to_float,
)


def derive_steps_intraday_metrics(
    *,
    steps_intraday_blob: dict[str, Any] | None,
    anchor: datetime,
    notes: list[str],
) -> dict[str, float | int | None]:
    derived: dict[str, float | int | None] = {}
    steps_series = extract_intraday_series(
        blob=steps_intraday_blob,
        dataset_key="activities-steps-intraday",
        anchor=anchor,
    ).window(180)
    if not steps_series.data:
        add_note(notes, "missing_intraday_steps")
        return derived

    hour = steps_series.window(60)
    recent_5 = steps_series.window(5)
    derived["stepsLast5m"] = recent_5.total()
    derived["stepsLast15m"] = steps_series.window(15).total()
    derived["stepsLast30m"] = steps_series.window(30).total()
    derived["stepsLast60m"] = hour.total()
    derived["stepsLast3h"] = steps_series.total()
    derived["stepBurst5m"] = steps_series.peak_sum(5)
    derived["zeroStreakMax60m"] = hour.zero_streak()
    derived["stepsSlopeLast60m"] = hour.slope()
    previous_10 = steps_series.window(15, skip=5).data
    if len(previous_10) == 10 and len(recent_5.data) == 5:
        derived["stepsAccel5to15m"] = sum(recent_5.data.values()) - sum(previous_10.values()) / 2
    derived["sedentaryMinsLast3h"] = sum(v == 0 for v in steps_series.data.values())
    return derived


def derive_calories_intraday_metrics(
    *,
    calories_intraday_blob: dict[str, Any] | None,
    anchor: datetime,
    notes: list[str],
) -> dict[str, float | None]:
    derived: dict[str, float | None] = {}
    calories_series = extract_intraday_series(
        blob=calories_intraday_blob,
        dataset_key="activities-calories-intraday",
        anchor=anchor,
    ).window(180)
    if not calories_series.data:
        add_note(notes, "missing_intraday_calories")
        return derived
    derived["caloriesOutLast3h"] = calories_series.total()
    return derived


def extract_steps_7d_values(*, blob: dict[str, Any] | None) -> list[float]:
    payload = blob_payload(blob)
    entries = payload.get("activities-steps")
    if not isinstance(entries, list):
        return []
    values: list[float] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        value = to_float(entry.get("value"))
        if value is not None:
            values.append(value)
    return values


def derive_steps_z_today(
    *,
    steps_7d_blob: dict[str, Any] | None,
    steps_today: float | None,
    notes: list[str],
) -> dict[str, float | None]:
    derived: dict[str, float | None] = {}
    steps_7d_values = extract_steps_7d_values(blob=steps_7d_blob)
    if steps_7d_values and steps_today is not None:
        mean_7d = statistics.mean(steps_7d_values)
        std_7d = stddev(steps_7d_values)
        if std_7d not in (None, 0):
            derived["stepsZToday"] = (steps_today - mean_7d) / std_7d
    else:
        add_note(notes, "missing_steps_7d")
    return derived
