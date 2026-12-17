"""Atomic, owner-scoped sync writes. The worker holds the owner lock and transaction."""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session, aliased

from app.db.models import WearableRevision, WearableSyncState
from app.schemas.wearable import Signal, WearableReading

_BATCH = 500


class WearableSyncRepository:
    def __init__(self, session: Session, owner: UUID) -> None:
        self.session = session
        self.owner = owner

    def try_lock(self) -> bool:
        """One import at a time per owner, released on commit, rollback or connection loss."""
        key = sa.func.hashtextextended(f"google-health-sync:{self.owner}", 0)
        return bool(self.session.scalar(sa.select(sa.func.pg_try_advisory_xact_lock(key))))

    def get(self, signal: Signal) -> WearableSyncState | None:
        return self.session.get(WearableSyncState, (self.owner, signal), populate_existing=True)

    def _state(self, signal: Signal, at: datetime) -> WearableSyncState:
        if at.utcoffset() is None:
            raise ValueError("A sync attempt needs an absolute time.")
        state = self.get(signal)
        if state is None:
            return WearableSyncState(user_id=self.owner, signal=signal)
        if at < state.last_attempt_at:
            raise ValueError("A sync attempt cannot be backdated.")
        return state

    def fail(
        self,
        signal: Signal,
        reason: str,
        *,
        attempted_at: datetime,
        retry_after: datetime | None = None,
    ) -> None:
        """Failures never discard previous coverage or advance the successful window."""
        if reason not in {"unsupported", "denied", "error"}:
            raise ValueError("Invalid sync failure.")
        state = self._state(signal, attempted_at)
        state.status = reason
        state.last_attempt_at = attempted_at
        state.retry_after = retry_after
        self.session.add(state)
        self.session.flush()

    def save(
        self,
        signal: Signal,
        readings: tuple[WearableReading, ...],
        *,
        through: datetime,
        received_at: datetime,
    ) -> None:
        """Commit the cursor with the readings, never before a complete provider response."""
        state = self._state(signal, received_at)
        if through.utcoffset() is None or through > received_at:
            raise ValueError("A sync window cannot end after receipt.")
        if state.through and through < state.through:
            raise ValueError("A sync checkpoint cannot move backwards.")

        # The provider supplies a current view. Only this database establishes local
        # revision order and first receipt. Ignore differences in those placeholders.
        records: dict[tuple[str, str], dict[str, object]] = {}
        for reading in readings:
            if reading.subject_id != str(self.owner) or reading.signal != signal:
                raise ValueError("Reading does not belong to this owner and signal.")
            if (reading.end_at or reading.start_at) > through:
                raise ValueError("Reading exceeds the sync window.")
            key = reading.source, reading.record_id
            fields = reading.model_dump(exclude={"subject_id", "revision", "available_at"})
            if records.setdefault(key, fields) != fields:
                raise ValueError("Conflicting copies of one reading in a sync window.")

        keys = list(records)
        for start in range(0, len(keys), _BATCH):
            batch = keys[start : start + _BATCH]
            previous = self._latest_versions(signal, batch)
            inserts = []
            for key in batch:
                fields = records[key]
                prior = previous.get(key)
                if prior is not None:
                    if all(getattr(prior, name) == value for name, value in fields.items()):
                        continue
                    if prior.available_at > received_at:
                        raise ValueError("A revision cannot predate the one it replaces.")
                inserts.append(
                    {
                        **fields,
                        "user_id": self.owner,
                        "revision": prior.revision + 1 if prior else 1,
                        "available_at": received_at,
                    }
                )
            if inserts:
                self.session.execute(sa.insert(WearableRevision.__table__), inserts)

        state.status = "ok" if any(r.value is not None for r in readings) else "absent"
        state.latest_reading_at = self._latest_measurement(signal, through)
        state.through = through
        state.last_success_at = state.last_attempt_at = received_at
        state.retry_after = None
        self.session.add(state)
        self.session.flush()

    def _current(self, signal: Signal) -> sa.ColumnElement[bool]:
        row = WearableRevision
        newer = aliased(row)
        return sa.and_(
            row.user_id == self.owner,
            row.signal == signal,
            ~sa.exists().where(
                newer.user_id == row.user_id,
                newer.signal == row.signal,
                newer.source == row.source,
                newer.record_id == row.record_id,
                newer.revision > row.revision,
            ),
        )

    def _latest_versions(
        self, signal: Signal, keys: list[tuple[str, str]]
    ) -> dict[tuple[str, str], WearableRevision]:
        # Match by stable identity even when a correction moved the measurement.
        row = WearableRevision
        statement = sa.select(row).where(
            self._current(signal), sa.tuple_(row.source, row.record_id).in_(keys)
        )
        return {(r.source, r.record_id): r for r in self.session.scalars(statement)}

    def _latest_measurement(self, signal: Signal, through: datetime) -> datetime | None:
        # A correction can move the previous most recent reading backwards or remove
        # its value. Use the indexed end time of the newest surviving measurement.
        row = WearableRevision
        measured = sa.func.coalesce(row.end_at, row.start_at)
        return self.session.scalar(
            sa.select(measured)
            .where(self._current(signal), row.value.is_not(None), measured <= through)
            .order_by(measured.desc())
            .limit(1)
        )
