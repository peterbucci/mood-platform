"""Replay a small, self-contained watch trace for each synthetic check-in."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.db.models import MoodEntry, MoodSnapshot
from app.demo import require_demo_database
from app.repositories.completion_repository import CompletionRepository
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary_snapshot import WatchProgress, WatchReadings
from app.schemas.predictors import (
    VERSION,
    WINDOW_MINUTES,
    CompletedPredictorSnapshot,
    PredictorSnapshot,
)
from app.schemas.wearable import UNITS, WearableReading
from app.services.diary_service import DiaryService, MissingEntry
from app.services.features.snapshot import build_completed_snapshot, build_snapshot
from app.services.features.windows import completed_window
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from app.services.snapshot_views import read_snapshot_pair
from app.services.watch_display import _follow_up

Scenario = Literal["full", "gap", "late", "zero"]
DELAY = timedelta(seconds=10)


def _trace(owner: UUID, cutoff: datetime, scenario: Scenario) -> StaticFitbitPayloadClient:
    # A fresh replay per entry keeps overlapping walkthrough attempts independent.
    # Even an empty trace explicitly bypasses the legacy payload environment.
    if scenario == "gap":
        return StaticFitbitPayloadClient(readings=())
    start, end = completed_window(cutoff, WINDOW_MINUTES)
    common = dict(subject_id=str(owner), source="demo", revision=1, time_zone="UTC")
    wake = end - timedelta(hours=2)
    rows = [
        WearableReading(
            **common,
            record_id="main-sleep",
            signal="sleep",
            start_at=wake - timedelta(hours=8),
            end_at=wake,
            available_at=wake,
            is_main_sleep=True,
            value=405 + end.day,
            unit="minutes",
        )
    ]
    for minute in range(WINDOW_MINUTES):
        at = start + timedelta(minutes=minute)
        for signal in ("steps", "heart_rate"):
            steps = 0 if scenario == "zero" else (minute + end.day) % 14
            late = scenario == "late" and signal == "steps"
            rows.append(
                WearableReading(
                    **common,
                    signal=signal,
                    record_id=f"{signal}-{minute}",
                    start_at=at,
                    end_at=at + timedelta(minutes=1),
                    available_at=cutoff + DELAY if late else cutoff,
                    value=steps if signal == "steps" else 64 + (minute + end.day) % 18,
                    unit=UNITS[signal],
                )
            )
    return StaticFitbitPayloadClient(readings=rows)


def enrich_entry(
    session: Session,
    *,
    owner_id: UUID,
    entry_id: UUID,
    observed_at: datetime,
    now: datetime,
    scenario: Scenario = "full",
    retrospective: bool = False,
) -> bool:
    """Fulfill once, using the observation for the original and a separate receipt cutoff."""
    require_demo_database(session)
    cutoff = observed_at.astimezone(UTC)
    reader = _trace(owner_id, cutoff, scenario)
    original = build_snapshot(reader, subject_id=str(owner_id), observed_at=cutoff)
    if retrospective:
        original.update(
            predictors={}, analysis_eligible=False, ineligibility_reason="retrospective"
        )
    PredictorSnapshot.model_validate(original).check_observation(cutoff, retrospective)
    if not DiaryRepository(session, owner_id).fulfill(entry_id, VERSION, original):
        return False
    job = CompletionRepository(session, owner_id).intent(entry_id)
    if job is not None:
        later = build_completed_snapshot(
            reader,
            subject_id=str(owner_id),
            observed_at=cutoff,
            availability_cutoff=min(now, job.availability_cutoff),
        )
        if now >= job.availability_cutoff:
            job.data = later
            job.finalized_at = now
        else:
            # No on-demand imports. The empty list also satisfies the preview constraint.
            job.request_signals = []
            job.preview = later
    return True


def process_pending(session: Session, *, owner_id: UUID, now: datetime) -> int:
    """Poll outside HTTP requests. The caller owns the transaction and clock."""
    require_demo_database(session)
    e, s = MoodEntry, MoodSnapshot
    pending = session.execute(
        sa.select(e.id, e.entry_at, e.source)
        .join(s, s.entry_id == e.id)
        .where(
            e.user_id == owner_id,
            e.schema_version == 1,
            e.created_at <= now - DELAY,
            e.entry_at <= now - DELAY,
            s.extractor_version == VERSION,
            s.fulfilled_at.is_(None),
        )
        .order_by(e.created_at, e.id)
        .limit(25)
        .with_for_update(of=s, skip_locked=True)
    ).all()
    count = 0
    for entry_id, cutoff, source in pending:
        count += enrich_entry(
            session,
            owner_id=owner_id,
            entry_id=entry_id,
            observed_at=cutoff,
            now=now,
            scenario="late" if source != "retrospective" else "full",
            retrospective=source == "retrospective",
        )
    # The finite fixture contains no arrivals beyond the first ten seconds.
    # Keep the full 24-hour deadline even if the demo runs overnight.
    repo = CompletionRepository(session, owner_id)
    for entry_id in repo.due_ids(now, 25):
        claimed = repo.claim(entry_id, now)
        if claimed is None or claimed[0].preview is None:
            continue
        job, cutoff = claimed
        final = CompletedPredictorSnapshot.model_validate(
            {**job.preview, "availability_cutoff": job.availability_cutoff}
        )
        final.check_observation(cutoff, False)
        job.data = final.model_dump(mode="json", exclude_unset=True)
        job.finalized_at = now
        job.preview = None
        count += 1
    return count


class DemoDiaryService(DiaryService):
    """Show fixture arrivals without a fake grant or any change to production consent."""

    def readings(self, entry_id: UUID) -> WatchReadings:
        require_demo_database(self.repo.session)
        rows = self.repo.snapshot_pairs([entry_id])
        if not rows:
            raise MissingEntry("Diary entry not found.")
        row = rows[0]
        if row["completion_version"] is None:
            return super().readings(entry_id)
        pair = read_snapshot_pair(row)
        now = self.clock()
        original = pair.real_time
        signals = _follow_up(row, pair, now) if original.signals else None
        signals = signals or original.signals
        display = WatchReadings(
            entry_id=entry_id,
            cutoff=pair.observed_at,
            status=signals.status() if signals else original.status,
            extractor_version=original.extractor_version,
            window_start=original.window_start,
            window_end=original.window_end,
            signals=signals,
        )
        if original.status == "unavailable":
            return display
        display.watch_status = {}
        for signal in UNITS:
            reading = getattr(signals, signal) if signals else None
            available = reading.available_at if reading else None
            display.watch_status[signal] = WatchProgress(
                state="waiting" if not reading else "expired" if reading.value is None else "ready",
                received_later=available is not None and available > pair.observed_at,
            )
        return display
