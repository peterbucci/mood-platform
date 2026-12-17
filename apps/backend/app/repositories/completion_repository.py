"""Durable follow-up intents. The original snapshot is never a write target here."""

from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.db.models import GoogleHealthConnection, MoodCompletion, MoodEntry, MoodSnapshot
from app.schemas.predictors import COMPLETION_VERSION, COMPLETION_WINDOW, VERSION
from app.schemas.wearable import UNITS, Signal


class CompletionRepository:
    def __init__(self, session: Session, owner: UUID) -> None:
        self.session = session
        self.owner = owner

    def _consent(self, now: datetime, *, lock: bool) -> tuple[UUID | None, frozenset[Signal]]:
        # No credentials or provider requests. Snapshot creation only reads committed
        # state. Workers recheck the grant under a shared lock through the write.
        g = GoogleHealthConnection
        query = sa.select(g.grant_id, g.status, g.granted, g.refresh_expires_at).where(
            g.user_id == self.owner
        )
        if lock:
            query = query.with_for_update(read=True, nowait=True)
        grant = self.session.execute(query).one_or_none()
        if (
            grant is None
            or grant.status != "connected"
            or grant.grant_id is None
            or (grant.refresh_expires_at is not None and now >= grant.refresh_expires_at)
        ):
            return None, frozenset()
        return grant.grant_id, frozenset(grant.granted)

    def enqueue(self, entry: MoodEntry, *, require_grant: bool) -> None:
        if entry.user_id != self.owner:
            raise ValueError("Cannot schedule another owner's check-in.")
        try:
            deadline = entry.entry_at.astimezone(UTC) + COMPLETION_WINDOW
        except OverflowError:
            # An out-of-range device clock must not prevent a diary save.
            return
        # A local replay stays local even if this owner previously used Google.
        grant_id, allowed = (
            self._consent(entry.created_at, lock=False)
            if require_grant
            else (None, frozenset(UNITS))
        )
        self.session.add(
            MoodCompletion(
                entry_id=entry.id,
                extractor_version=VERSION,
                completion_version=COMPLETION_VERSION,
                availability_cutoff=deadline,
                grant_id=grant_id,
                granted=sorted(allowed),
            )
        )

    def _jobs(self) -> sa.Select:
        c, e = MoodCompletion, MoodEntry
        return (
            sa.select(c, e.entry_at)
            .join(e, e.id == c.entry_id)
            .where(
                e.user_id == self.owner,
                e.schema_version == 1,
                e.source != "retrospective",
                c.extractor_version == VERSION,
                c.completion_version == COMPLETION_VERSION,
            )
        )

    def _due(self, now: datetime) -> sa.Select:
        c, s = MoodCompletion, MoodSnapshot
        return (
            self._jobs()
            .join(s, sa.and_(s.entry_id == c.entry_id, s.extractor_version == c.extractor_version))
            .where(
                c.availability_cutoff <= now,
                c.finalized_at.is_(None),
                s.fulfilled_at.is_not(None),
            )
        )

    def due_ids(self, now: datetime, limit: int) -> list[UUID]:
        c = MoodCompletion
        query = (
            self._due(now)
            .with_only_columns(c.entry_id)
            .order_by(c.availability_cutoff, c.entry_id)
            .limit(limit)
        )
        return list(self.session.scalars(query))

    def claim(self, entry_id: UUID, now: datetime) -> tuple[MoodCompletion, datetime] | None:
        # Recheck deletion, ownership and deadline after the initial scan. Holding
        # the row until commit serializes finalization with delete and other workers.
        row = self.session.execute(
            self._due(now)
            .where(MoodCompletion.entry_id == entry_id)
            .with_for_update(of=MoodCompletion, skip_locked=True)
        ).one_or_none()
        return (row[0], row[1]) if row else None

    def intent(self, entry_id: UUID) -> MoodCompletion | None:
        return self.session.scalar(self._jobs().where(MoodCompletion.entry_id == entry_id))

    def access(
        self, job: MoodCompletion | None, now: datetime, *, live_without_intent: bool = False
    ) -> tuple[bool, frozenset[Signal]]:
        if job is not None and job.grant_id is None:
            # No grant at submission means either synthetic sources only or no scopes.
            return False, frozenset(job.granted)
        if job is None and not live_without_intent:
            return False, frozenset(UNITS)
        grant_id, allowed = self._consent(now, lock=True)
        if job is not None:
            # Reconnecting or granting another scope cannot expand a saved job.
            if grant_id != job.grant_id:
                return False, frozenset()
            allowed = allowed.intersection(job.granted)
        return grant_id is not None, allowed
