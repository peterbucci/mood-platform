from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from app.services.features.shared import (
    MinuteSeries,
    add_note,
    blob_payload,
    eligible_minutes,
    is_missing_blob,
    sum_non_null,
    to_float,
)


def derive_azm_intraday_metrics(
    *,
    azm_intraday_blob: dict[str, Any] | None,
    anchor: datetime,
    notes: list[str],
) -> dict[str, float | int | None]:
    dataset = extract_azm_dataset(payload=blob_payload(azm_intraday_blob))
    rows = eligible_minutes(dataset, anchor)

    def series(*names: str) -> MinuteSeries:
        values = {}
        for at, point in rows.items():
            if isinstance(point, Mapping):
                raw = next((point[key] for key in names if key in point), None)
            else:
                raw = point if "value" in names else None
            value = to_float(raw)
            if value is not None and math.isfinite(value) and value >= 0:
                values[at] = value
        return MinuteSeries(anchor, values)

    total = series("activeZoneMinutes", "value", "minutes")
    if is_missing_blob(azm_intraday_blob) or not total.data:
        add_note(notes, "missing_intraday_azm")
        return {}

    fat = series("fatBurnActiveZoneMinutes", "fatBurn")
    cardio = series("cardioActiveZoneMinutes", "cardio")
    peak = series("peakActiveZoneMinutes", "peak")
    hour = total.window(60)
    cardio_30 = cardio.window(30).total()
    peak_30 = peak.window(30).total()
    return {
        "azmLast30m": total.window(30).total(),
        "azmLast60m": hour.total(),
        "azmFatBurnLast30m": fat.window(30).total(),
        "azmCardioLast30m": cardio_30,
        "azmPeakLast30m": peak_30,
        "azmIntensityMinutes30m": sum_non_null([cardio_30, peak_30]),
        "azmIntensityMinutes60m": sum_non_null(
            [cardio.window(60).total(), peak.window(60).total()]
        ),
        "azmZeroStreakMax60m": hour.zero_streak(),
        "azmSlopeLast60m": hour.slope(),
        "azmSpike30m": hour.peak_sum(30),
        "azmFatBurnMinutes": fat.total(),
        "azmCardioMinutes": cardio.total(),
        "azmPeakMinutes": peak.total(),
    }


def extract_azm_dataset(*, payload: dict[str, Any]) -> list[Any]:
    for key in (
        "activities-active-zone-minutes-intraday",
        "activities-active-zone-minutes",
        "activities-azm-intraday",
    ):
        parent = payload.get(key)
        if isinstance(parent, Mapping):
            dataset = parent.get("dataset")
            if isinstance(dataset, list):
                if (
                    parent.get("datasetInterval", 1) != 1
                    or parent.get("datasetType", "minute") != "minute"
                ):
                    return []
                return [
                    {"dateTime": parent.get("dateTime"), **point}
                    for point in dataset
                    if isinstance(point, Mapping)
                ]
        if isinstance(parent, list):
            return [
                {"dateTime": entry.get("dateTime"), **point}
                for entry in parent
                if isinstance(entry, Mapping) and isinstance(entry.get("minutes"), list)
                for point in entry["minutes"]
                if isinstance(point, Mapping)
            ]
    return []
