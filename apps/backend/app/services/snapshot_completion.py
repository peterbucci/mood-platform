"""Recompute pending previews and seal the secondary view from local revisions only."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.repositories.completion_repository import CompletionRepository
from app.repositories.wearable_repository import WearableRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.predictors import COMPLETION_WINDOW, CompletedPredictorSnapshot
from app.services.features.snapshot import build_completed_snapshot

logger = logging.getLogger(__name__)


def finalize_due_once(
    factory: sessionmaker[Session],
    owner: UUID,
    *,
    limit: int = 100,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    return _process(factory, owner, limit=limit, clock=clock, preview=False)


def refresh_previews_once(
    factory: sessionmaker[Session],
    owner: UUID,
    *,
    limit: int = 100,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    return _process(factory, owner, limit=limit, clock=clock, preview=True)


def _needs_sync(data: dict[str, object], requested: list[str]) -> list[str]:
    # An explicitly measured zero is present. Extra minutes can still improve
    # partial coverage even when a usable average is already visible.
    signals = CompletedPredictorSnapshot.model_validate(data).signals
    remaining = []
    for signal in requested:
        reading = getattr(signals, signal)
        if reading.missing_reason in {"unsupported", "unsupported_interval", "denied"}:
            continue
        if reading.missing_reason or reading.coverage < 1:
            remaining.append(signal)
    return remaining


def _process(
    factory: sessionmaker[Session],
    owner: UUID,
    *,
    limit: int,
    clock: Callable[[], datetime],
    preview: bool,
) -> int:
    """Each claim, read and write shares a transaction. A crash leaves the job pending."""
    with factory() as session:
        due = CompletionRepository(session, owner).due_ids(clock(), limit, preview=preview)
    count = 0
    for entry_id in due:
        try:
            with factory.begin() as session:
                # A sync can already have timestamped a revision without committing
                # it yet. Never seal the view in the middle of an import.
                if not WearableSyncRepository(session, owner).try_lock():
                    break
                repo = CompletionRepository(session, owner)
                now = clock()
                claimed = repo.claim(entry_id, now, preview=preview)
                if claimed is None:
                    continue
                job, observed_at = claimed
                cutoff = observed_at.astimezone(UTC)
                if job.availability_cutoff != cutoff + COMPLETION_WINDOW:
                    raise ValueError("Completion deadline does not match the observation.")
                google, allowed = repo.access(job, now)
                data = build_completed_snapshot(
                    WearableRepository(session, owner, google_only=google),
                    subject_id=str(owner),
                    observed_at=cutoff,
                    availability_cutoff=now if preview else job.availability_cutoff,
                    allowed_signals=allowed,
                )
                job.preview_due = False
                if preview:
                    job.preview = data
                    # Only narrow this set. No edit, read, replay or later
                    # scheduled import can create a second on-demand request.
                    job.request_signals = _needs_sync(data, job.request_signals or [])
                else:
                    job.data = data
                    job.finalized_at = clock()
                    job.preview = None
                    if job.request_signals is not None:
                        job.request_signals = []
            count += 1
        except Exception:
            # Retry independently. Diagnostics must not contain readings, IDs or grant data.
            logger.warning("Wearable completion deferred. Retrying on a later iteration.")
    return count
