from __future__ import annotations

import statistics

from app.services.features.shared import MINUTE, MinuteSeries, add_note, stddev


def derive_heart_intraday_metrics(
    series: MinuteSeries, notes: list[str]
) -> dict[str, float | None]:
    hour = series.window(60)
    if not hour.data:
        add_note(notes, "missing_intraday_heart")
        return {}
    recent = series.window(5).data
    quarter = series.window(15).data
    half_hour = series.window(30)
    derived = {
        "hrAvgLast5m": statistics.mean(recent.values()) if recent else None,
        "hrAvgLast15m": statistics.mean(quarter.values()) if quarter else None,
        "hrAvgLast60m": statistics.mean(hour.data.values()),
        "hrMinLast15m": min(quarter.values(), default=None),
        "hrMaxLast15m": max(quarter.values(), default=None),
        "hrSlopeLast30m": half_hour.slope(),
        "hrStdLast30m": stddev(list(half_hour.data.values())),
        "hrStdLast60m": stddev(list(hour.data.values())),
        "hrSlopeLast60m": hour.slope(),
    }
    if recent:
        latest = max(recent)
        derived["hrNow"] = recent[latest]
        for minutes in (5, 15):
            earlier = hour.data.get(latest - minutes * MINUTE)
            if earlier is not None:
                derived[f"hrDelta{minutes}m"] = recent[latest] - earlier
    else:
        add_note(notes, "stale_intraday_heart")
    return derived


def compute_day_hr_stats(
    intraday_hr_series: list[float],
) -> tuple[float | None, float | None, float | None]:
    if not intraday_hr_series:
        return (None, None, None)
    return (
        float(sum(intraday_hr_series) / len(intraday_hr_series)),
        float(min(intraday_hr_series)),
        float(max(intraday_hr_series)),
    )
