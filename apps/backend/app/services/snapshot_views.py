"""Validate each view against its own stored intent, independently of current settings."""

from collections.abc import Mapping
from datetime import UTC
from typing import Any

from app.schemas.diary_snapshot import DisplaySignals, ExportedPair, ExportedView
from app.schemas.predictors import (
    COMPLETION_VERSION,
    COMPLETION_WINDOW,
    VERSION,
    CompletedPredictorSnapshot,
    PredictorSnapshot,
)


def _read_view(row: Mapping[str, Any], *, completed: bool) -> ExportedView:
    unavailable = ExportedView(status="unavailable")
    if row["schema_version"] != 1 or row["extractor_version"] != VERSION:
        return unavailable

    cutoff = row["cutoff"].astimezone(UTC)
    availability = cutoff
    version = None
    data, finalized = row["data"], row["fulfilled_at"]
    try:
        if completed:
            if (
                row["retrospective"]
                or row["completion_version"] != COMPLETION_VERSION
                or row["availability_cutoff"] != cutoff + COMPLETION_WINDOW
            ):
                return unavailable
            availability = row["availability_cutoff"]
            version = COMPLETION_VERSION
            data, finalized = row["completed_data"], row["finalized_at"]
        if finalized is None and data is None:
            return ExportedView(
                status="pending",
                extractor_version=VERSION,
                availability_cutoff=availability,
                completion_version=version,
            )
        if finalized is None:
            return unavailable
        if completed:
            stored = CompletedPredictorSnapshot.model_validate(data)
            if stored.availability_cutoff != availability or finalized < availability:
                return unavailable
        else:
            stored = PredictorSnapshot.model_validate(data)
        stored.check_observation(cutoff, row["retrospective"])
        signals = DisplaySignals.model_validate(stored.signals)
    except (ValueError, OverflowError):
        return unavailable

    return ExportedView(
        status=signals.status(),
        extractor_version=stored.extractor_version,
        window_start=stored.window_start,
        window_end=stored.window_end,
        availability_cutoff=availability,
        finalized_at=finalized,
        completion_version=version,
        signals=signals,
        predictors=stored.predictors,
        ineligibility_reason=stored.ineligibility_reason,
    )


def read_original_view(row: Mapping[str, Any]) -> ExportedView:
    """Validate the original observation without reading a later view."""
    return _read_view(row, completed=False)


def read_snapshot_pair(row: Mapping[str, Any]) -> ExportedPair:
    return ExportedPair(
        entry_id=row["entry_id"],
        revision=row["revision"],
        observed_at=row["cutoff"],
        retrospective=bool(row["retrospective"]),
        real_time=read_original_view(row),
        completed=_read_view(row, completed=True),
    )
