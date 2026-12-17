"""A local-only projection of saved check-in readings for the owner, never for prediction."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary_snapshot import (
    DisplayReading,
    DisplaySignals,
    SnapshotPair,
    WatchProgress,
    WatchReadings,
    WatchState,
)
from app.schemas.predictors import CompletedPredictorSnapshot
from app.schemas.wearable import Signal
from app.services.google_health_service import SIGNALS
from app.services.snapshot_views import read_snapshot_pair


def _access(
    row: Mapping[str, Any], repo: DiaryRepository, now: datetime
) -> tuple[set[str], WatchState]:
    """An old or replacement grant can never add permissions to this check-in."""
    if not repo.require_grant or (row["grant_id"] is None and row["granted"]):
        return set(), "disabled"
    current = repo.watch_connection()
    if not current or current[0] == "disconnected":
        return set(), "disconnected"
    status, grant_id, granted, expires = current
    if status == "reconnect_required" or (expires is not None and expires <= now):
        return set(), "reconnect_required"
    if status != "connected" or not grant_id or grant_id != row["grant_id"]:
        return set(), "denied"
    if row["request_signals"] is None:
        return set(), "disabled"
    return set(granted).intersection(row["granted"]), "denied"


def _follow_up(row: Mapping[str, Any], pair: SnapshotPair, now: datetime) -> DisplaySignals | None:
    # The paired read has already verified the original and the sealed result.
    # Interim data belongs only to this display, never the export or /snapshot.
    if pair.completed.finalized_at is not None:
        return pair.completed.signals if pair.completed.finalized_at <= now else None
    if pair.completed.status != "pending" or row["preview"] is None:
        return None
    try:
        preview = CompletedPredictorSnapshot.model_validate(row["preview"])
        preview.check_observation(pair.observed_at, pair.retrospective)
        if preview.availability_cutoff > now:
            return None
        return DisplaySignals.model_validate(preview.signals)
    except (ValueError, OverflowError):
        return None


def _choose(original: DisplayReading, later: DisplayReading | None) -> DisplayReading:
    if later is None:
        return original
    # Keep valid measurements (including zero) if a follow-up could not fill the window.
    if original.value is not None and (
        later.value is None or (not original.missing_reason and later.missing_reason)
    ):
        return original
    return later


def _state(
    reading: DisplayReading | None,
    *,
    blocked: WatchState | None,
    sync_status: str | None,
    expired: bool,
) -> WatchState:
    if (
        reading is not None
        and reading.value is not None
        and reading.missing_reason is None
        and reading.coverage == 1
    ):
        return "ready"
    if blocked:
        return blocked
    reason = reading.missing_reason if reading else None
    if reason == "denied" or sync_status == "denied":
        return "denied"
    if reason in ("unsupported", "unsupported_interval") or sync_status == "unsupported":
        return "unsupported"
    if expired:
        return "expired"
    return "temporary_error" if sync_status == "error" else "waiting"


def watch_readings(row: Mapping[str, Any], repo: DiaryRepository, now: datetime) -> WatchReadings:
    pair = read_snapshot_pair(row)
    initial = pair.real_time
    display = WatchReadings(
        entry_id=pair.entry_id,
        cutoff=pair.observed_at,
        status=initial.status,
        extractor_version=initial.extractor_version,
        window_start=initial.window_start,
        window_end=initial.window_end,
        signals=initial.signals,
    )
    deadline = pair.completed.availability_cutoff
    if initial.status == "unavailable" or deadline is None:
        return display

    allowed, blocked = _access(row, repo, now)
    expired = now >= deadline
    follow_up = _follow_up(row, pair, now) if allowed and initial.signals else None
    states = repo.watch_sync_states() if allowed and repo.sync_enabled and not expired else {}
    progress: dict[Signal, WatchProgress] = {}
    selected: dict[Signal, DisplayReading] = {}
    for signal in SIGNALS:
        permitted = signal in allowed
        reading = None
        if initial.signals is not None:
            later = getattr(follow_up, signal) if follow_up and permitted else None
            reading = _choose(getattr(initial.signals, signal), later)
            selected[signal] = reading
        state = _state(
            reading,
            blocked=blocked if not permitted else (None if repo.sync_enabled else "disabled"),
            sync_status=states.get(signal),
            expired=expired,
        )
        progress[signal] = WatchProgress(
            state=state,
            received_later=bool(
                reading is not None
                and reading.value is not None
                and reading.available_at is not None
                and reading.available_at > pair.observed_at
            ),
        )
    display.watch_status = progress
    if selected:
        display.signals = DisplaySignals.model_validate(selected)
        display.status = display.signals.status()
    elif expired:
        # An offline worker cannot extend the waiting window.
        display.status = "missing"
    return display
