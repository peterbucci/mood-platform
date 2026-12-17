"""Durable follow-up intents. The original snapshot is never a write target here."""

from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.db.models import GoogleHealthConnection, MoodCompletion, MoodEntry, MoodSnapshot
from app.schemas.predictors import COMPLETION_VERSION, COMPLETION_WINDOW, VERSION, WINDOW_MINUTES
from app.schemas.wearable import UNITS, Signal, WearableQuery


class SyncDemand(NamedTuple):
    grant_id: UUID
    earliest: datetime
    requested: bool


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

    def enqueue(self, entry: MoodEntry, *, require_grant: bool, sync_enabled: bool = False) -> None:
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
        # This intent commits with the entry. The worker narrows the eligible
        # scopes to actual gaps before any check-in-triggered provider call.
        enabled = sync_enabled and grant_id is not None
        request = enabled and entry.created_at < deadline
        self.session.add(
            MoodCompletion(
                entry_id=entry.id,
                extractor_version=VERSION,
                completion_version=COMPLETION_VERSION,
                availability_cutoff=deadline,
                grant_id=grant_id,
                granted=sorted(allowed),
                request_signals=sorted(allowed) if request else ([] if enabled else None),
                preview_due=request,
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

    def _due(self, now: datetime, *, preview: bool) -> sa.Select:
        c, s = MoodCompletion, MoodSnapshot
        when = (
            sa.and_(c.preview_due, MoodEntry.entry_at <= now, c.availability_cutoff > now)
            if preview
            else c.availability_cutoff <= now
        )
        return (
            self._jobs()
            .join(s, sa.and_(s.entry_id == c.entry_id, s.extractor_version == c.extractor_version))
            .where(
                when,
                c.finalized_at.is_(None),
                s.fulfilled_at.is_not(None),
            )
        )

    def due_ids(self, now: datetime, limit: int, *, preview: bool = False) -> list[UUID]:
        c = MoodCompletion
        query = (
            self._due(now, preview=preview)
            .with_only_columns(c.entry_id)
            .order_by(c.availability_cutoff, c.entry_id)
            .limit(limit)
        )
        return list(self.session.scalars(query))

    def claim(
        self, entry_id: UUID, now: datetime, *, preview: bool = False
    ) -> tuple[MoodCompletion, datetime] | None:
        # Recheck deletion, ownership and deadline after the initial scan. Holding
        # the row until commit serializes finalization with delete and other workers.
        row = self.session.execute(
            self._due(now, preview=preview)
            .where(MoodCompletion.entry_id == entry_id)
            .with_for_update(of=MoodCompletion, skip_locked=True)
        ).one_or_none()
        return (row[0], row[1]) if row else None

    def intent(self, entry_id: UUID) -> MoodCompletion | None:
        return self.session.scalar(self._jobs().where(MoodCompletion.entry_id == entry_id))

    def _active(self, signal: Signal, now: datetime) -> sa.Select:
        c, e = MoodCompletion, MoodEntry
        return self._jobs().where(
            c.request_signals.is_not(None),
            c.finalized_at.is_(None),
            sa.any_(c.granted) == signal,
            c.availability_cutoff > now,
            e.entry_at <= now,
        )

    def demand(self, signal: Signal, now: datetime) -> SyncDemand | None:
        """Coalesce all open windows for one owner and the current consent.

        The first preview filters out satisfied signals. After the first attempt,
        the scheduled import continues to cover gaps until their deadline.
        """
        c, g, e = MoodCompletion, GoogleHealthConnection, MoodEntry
        requested = sa.and_(c.preview.is_not(None), sa.any_(c.request_signals) == signal)
        reading = c.preview["signals"][signal]
        query = (
            self._active(signal, now)
            .join(g, sa.and_(g.user_id == e.user_id, g.grant_id == c.grant_id))
            .where(
                g.status == "connected",
                sa.any_(g.granted) == signal,
                sa.or_(g.refresh_expires_at.is_(None), g.refresh_expires_at > now),
                sa.or_(
                    requested,
                    c.preview.is_(None),
                    reading["missing_reason"].astext.is_not(None),
                    # A usable average can still be missing minutes. Keep its
                    # window in scheduled imports even after the early request.
                    reading["observed_minutes"].as_integer() < WINDOW_MINUTES,
                ),
            )
            .with_only_columns(c.grant_id, sa.func.min(e.entry_at), sa.func.bool_or(requested))
            .group_by(c.grant_id)
        )
        row = self.session.execute(query).one_or_none()
        return SyncDemand(*row) if row else None

    def import_succeeded(
        self, signal: Signal, grant_id: UUID, query: WearableQuery, received_at: datetime
    ) -> None:
        """An in-flight scheduled import can also satisfy a newly committed request."""
        c, e = MoodCompletion, MoodEntry
        # Only consume requests covered by this page set. The incremental cursor
        # may still be catching up, or an offline check-in may predate its start.
        if signal == "sleep":
            first = query.start + timedelta(days=1)
            covers_end = e.entry_at <= query.end
        else:
            first = query.start + timedelta(minutes=WINDOW_MINUTES)
            covers_end = e.entry_at < query.end + timedelta(minutes=1)
        ids = (
            self._active(signal, received_at)
            .where(c.grant_id == grant_id, e.entry_at >= first, covers_end)
            .with_only_columns(c.entry_id)
        )
        self.session.execute(
            sa.update(c)
            .where(
                c.entry_id.in_(ids),
                c.extractor_version == VERSION,
                c.completion_version == COMPLETION_VERSION,
                c.finalized_at.is_(None),
            )
            .values(
                request_signals=sa.func.array_remove(c.request_signals, signal),
                preview_due=True,
            )
            .execution_options(synchronize_session=False)
        )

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
