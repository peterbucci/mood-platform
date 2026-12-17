"""Finalize the secondary view without fetching from a device or touching the primary."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from app.repositories.completion_repository import CompletionRepository
from app.repositories.wearable_repository import WearableRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.predictors import COMPLETION_WINDOW
from app.services.features.snapshot import build_completed_snapshot

logger = logging.getLogger(__name__)


def finalize_due_once(
    factory: sessionmaker[Session],
    owner: UUID,
    *,
    limit: int = 100,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    """Each claim, read and write shares a transaction. A crash leaves the job pending."""
    with factory() as session:
        due = CompletionRepository(session, owner).due_ids(clock(), limit)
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
                claimed = repo.claim(entry_id, now)
                if claimed is None:
                    continue
                job, observed_at = claimed
                cutoff = observed_at.astimezone(UTC)
                if job.availability_cutoff != cutoff + COMPLETION_WINDOW:
                    raise ValueError("Completion deadline does not match the observation.")
                google, allowed = repo.access(job, now)
                job.data = build_completed_snapshot(
                    WearableRepository(session, owner, google_only=google),
                    subject_id=str(owner),
                    observed_at=cutoff,
                    availability_cutoff=job.availability_cutoff,
                    allowed_signals=allowed,
                )
                job.finalized_at = clock()
            count += 1
        except Exception:
            # Retry independently. Diagnostics must not contain readings, IDs or grant data.
            logger.warning("Wearable completion deferred. Retrying on a later iteration.")
    return count
