"""Within-person features for offline H6 comparisons, separate from the frozen v3 vector."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from statistics import fmean
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from app.schemas.diary import CheckIn
from app.schemas.predictors import VERSION, WINDOW_MINUTES, PredictorSnapshot, SensorPredictors
from app.schemas.wearable import Signal, WearableQuery, WearableReading
from app.services.features.reference_windows import reference_windows, usable_clock_window
from app.services.features.snapshot import minute_predictor
from app.services.features.windows import completed_window

if TYPE_CHECKING:
    from app.services.fitbit_data_client import WearableReader

FEATURE_VERSION = "personal-baselines-v1"
NAMES: dict[Signal, str] = {
    "steps": "steps_per_observed_minute",
    "heart_rate": "mean_heart_rate_bpm",
    "sleep": "sleep_minutes",
}
DAY = timedelta(days=1)
LOOKBACK = 30


@dataclass(frozen=True)
class Reference:
    valid_days: int
    minimum_days: int
    omitted_days: dict[str, int]
    mean: float | None
    deviation: float | None
    missing_reason: str | None


@dataclass(frozen=True)
class SignalHistory:
    seven: Reference
    thirty: Reference
    change_per_day: float | None
    change_missing_reason: str | None


@dataclass(frozen=True)
class PersonalFeatures:
    cutoff: datetime
    study_start: datetime
    study_zone: str
    observation_zone: str
    raw: SensorPredictors
    signals: dict[Signal, SignalHistory]
    extractor_version: str = VERSION
    feature_version: str = FEATURE_VERSION

    def groups(self, *, include_rates: bool = False) -> dict[str, dict[str, float]]:
        """Numeric columns only. H6 adds one deviation group to raw on matched cases."""
        groups = {"raw": self.raw.model_dump(exclude_none=True)}
        for days, attr in ((7, "seven"), (30, "thirty")):
            means = groups[f"means_{days}d"] = {}
            deviations = groups[f"deviations_{days}d"] = {}
            for signal, name in NAMES.items():
                ref: Reference = getattr(self.signals[signal], attr)
                if ref.mean is not None and ref.deviation is not None:
                    means[f"{name}_mean_{days}d"] = ref.mean
                    deviations[f"{name}_deviation_{days}d"] = ref.deviation
        if include_rates:
            groups["change_per_day"] = {
                f"{name}_change_per_day": change
                for signal, name in NAMES.items()
                if (change := self.signals[signal].change_per_day) is not None
            }
        return groups


# Each local date consumes exactly one slot, even at enrollment or across a clock gap.
# A string is the reason that slot cannot supply a number.
Slot = float | str


def _history(
    current: float | None, slots: list[Slot], previous: Slot, blocked: str | None
) -> SignalHistory:
    def reference(days: int, minimum: int) -> Reference:
        window = slots[:days]
        values = [v for v in window if not isinstance(v, str)]
        omitted = Counter(v for v in window if isinstance(v, str))
        reason = blocked or ("insufficient_history" if len(values) < minimum else None)
        mean = fmean(values) if reason is None else None
        delta = current - mean if current is not None and mean is not None else None
        return Reference(len(values), minimum, dict(omitted), mean, delta, reason)

    change = current - previous if current is not None and not isinstance(previous, str) else None
    return SignalHistory(
        reference(7, 5),
        reference(30, 20),
        change,
        previous if isinstance(previous, str) else None,
    )


@dataclass(frozen=True)
class _Study:
    subject_id: str
    start: datetime
    zone: ZoneInfo
    snapshot: PredictorSnapshot

    @property
    def first_day(self) -> date:
        local = self.start.astimezone(self.zone)
        return local.date() if local.time() == time.min else local.date() + DAY

    def read(
        self, reader: "WearableReader", signals: frozenset[Signal], start: datetime, end: datetime
    ) -> list[WearableReading]:
        # The reader resolves moved revisions before windowing. All reference dates use
        # the SAME receipt deadline, even if the worker was offline on those dates.
        query = WearableQuery(
            subject_id=self.subject_id,
            signals=signals,
            start=start,
            end=end,
            as_of=self.snapshot.cutoff,
        )
        return [
            r
            for r in reader.read(query)
            if r.subject_id == self.subject_id
            and r.signal in signals
            and r.source == getattr(self.snapshot.signals, r.signal).source
            and r.available_at <= query.as_of
            and query.in_window(r)
        ]


def _minutes(
    reader: "WearableReader", study: _Study, signals: frozenset[Signal]
) -> dict[Signal, list[Slot]]:
    result: dict[Signal, list[Slot]] = {signal: [] for signal in signals}
    for anchor in reference_windows(study.snapshot.cutoff, study.zone.key, LOOKBACK):
        if anchor is None:
            for slots in result.values():
                slots.append("ambiguous_clock")
            continue
        start, end = completed_window(anchor, WINDOW_MINUTES)
        if start < study.start or anchor.astimezone(study.zone).date() < study.first_day:
            for slots in result.values():
                slots.append("before_study")
            continue
        rows = study.read(reader, signals, start, end)
        for signal, slots in result.items():
            samples = [r for r in rows if r.signal == signal]
            if any(r.time_zone != study.zone.key for r in samples):
                slots.append("zone_changed")
                continue
            value, reason = minute_predictor(signal, samples, anchor)
            slots.append(value if value is not None else reason or "absent")
    return result


def _sleep(reader: "WearableReader", study: _Study) -> tuple[list[Slot], Slot]:
    """One main sleep per earlier study date. Never replace the current night with a nap."""
    cutoff = study.snapshot.cutoff
    today = cutoff.astimezone(study.zone).date()
    wake = study.snapshot.signals.sleep.wake_date
    assert wake is not None
    # Include a margin for local calendar boundaries. Sleep eligibility uses end time.
    start = max(study.start, cutoff - (LOOKBACK + 2) * DAY)
    rows = study.read(reader, frozenset({"sleep"}), start, cutoff) if start < cutoff else []
    nights: dict[date, WearableReading] = {}
    missing: dict[date, str] = {}
    for r in sorted(rows, key=lambda r: (cutoff - (r.end_at or r.start_at), r.record_id)):
        day = (r.end_at or r.start_at).astimezone(study.zone).date()
        if r.is_main_sleep and r.end_at and r.value:
            nights.setdefault(day, r)
        elif r.missing_reason:
            missing.setdefault(day, r.missing_reason)

    def slot(day: date) -> Slot:
        if day == wake:
            return "current_sleep"
        if day < study.first_day:
            return "before_study"
        night = nights.get(day)
        if night is None or night.value is None:
            return missing.get(day, "absent")
        if night.start_at < study.start:
            return "before_study"
        if night.time_zone != study.zone.key:
            return "zone_changed"
        return night.value

    return [slot(today - i * DAY) for i in range(1, LOOKBACK + 1)], slot(wake - DAY)


def personal_features(
    reader: "WearableReader",
    *,
    subject_id: str,
    snapshot: PredictorSnapshot,
    study_start: datetime,
    study_zone: str,
    observation_zone: str,
) -> PersonalFeatures:
    """Use a validated real-time snapshot and the same owner's stored or synthetic revisions."""
    if (
        not isinstance(snapshot, PredictorSnapshot)
        or snapshot.ineligibility_reason == "retrospective"
    ):
        raise ValueError("Use a real-time snapshot from a non-retrospective observation.")
    if study_start.utcoffset() is None or study_start.astimezone(UTC) > snapshot.cutoff:
        raise ValueError("Use an offset-aware study start at or before the observation.")
    zone = ZoneInfo(CheckIn.valid_zone(study_zone))
    CheckIn.valid_zone(observation_zone)
    study = _Study(subject_id, study_start.astimezone(UTC), zone, snapshot)
    raw = snapshot.predictors
    blocked: dict[Signal, str] = {}
    for signal, name in NAMES.items():
        summary = getattr(snapshot.signals, signal)
        if getattr(raw, name) is None:
            blocked[signal] = summary.missing_reason or "absent"
        elif observation_zone != study_zone:
            blocked[signal] = "zone_changed"
        elif signal == "sleep":
            if summary.time_zone != study_zone:
                blocked[signal] = "zone_changed"
            elif summary.wake_date != summary.latest_at.astimezone(zone).date():
                raise ValueError("Sleep wake date disagrees with the recorded end time.")
        elif not usable_clock_window(snapshot.cutoff, study_zone):
            blocked[signal] = "ambiguous_clock"

    minute_signals = frozenset(s for s in NAMES if s != "sleep" and s not in blocked)
    if minute_signals:
        # The frozen v3 minute summaries carry a source but no IANA zone. Verify
        # the source's original clock without rebuilding or replacing the raw inputs.
        current = study.read(reader, minute_signals, snapshot.window_start, snapshot.window_end)
        for signal in minute_signals:
            zones = {r.time_zone for r in current if r.signal == signal}
            if zones != {study_zone}:
                blocked[signal] = "zone_changed" if zones else "unknown_zone"
        minute_signals = minute_signals.difference(blocked)
    windows = _minutes(reader, study, minute_signals) if minute_signals else {}
    histories = {}
    for signal, name in NAMES.items():
        reason = blocked.get(signal)
        if reason:
            slots, previous = [reason] * LOOKBACK, reason
        elif signal == "sleep":
            slots, previous = _sleep(reader, study)
        else:
            slots = windows[signal]
            previous = slots[0]
        histories[signal] = _history(getattr(raw, name), slots, previous, reason)
    return PersonalFeatures(
        snapshot.cutoff, study.start, study_zone, observation_zone, raw, histories
    )
