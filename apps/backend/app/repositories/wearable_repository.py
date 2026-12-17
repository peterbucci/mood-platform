"""Owner-scoped historical reads. The caller owns the ingestion transaction."""

from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from app.db.models import WearableRevision
from app.schemas.wearable import GOOGLE_WEARABLES_SOURCE, WearableQuery, WearableReading


class WearableRepository:
    def __init__(self, session: Session, owner: UUID, *, google_only: bool | None = None) -> None:
        self.session = session
        self.owner = owner
        self.google_only = google_only

    def add(self, reading: WearableReading) -> None:
        """Accept a new revision or an identical retry without moving first receipt."""
        if reading.subject_id != str(self.owner):
            raise ValueError("Wearable subject does not match this owner.")
        fields = reading.model_dump(exclude={"subject_id"})
        created = self.session.scalar(
            insert(WearableRevision)
            .values(user_id=self.owner, **fields)
            .on_conflict_do_nothing()
            .returning(WearableRevision.revision)
        )
        if created is not None:
            return

        # A later sync, even one with a backdated timestamp, cannot change earlier reads.
        key = self.owner, reading.signal, reading.source, reading.record_id, reading.revision
        prior = self.session.get(WearableRevision, key)
        del fields["available_at"]
        if prior is None or any(getattr(prior, k) != value for k, value in fields.items()):
            raise ValueError("Conflicting readings for one source revision.")

    def read(self, query: WearableQuery) -> tuple[WearableReading, ...]:
        if query.subject_id != str(self.owner) or not query.signals:
            return ()

        row = WearableRevision
        newer = aliased(row)
        # This lookup spans all observation times. A correction that moved outside
        # the requested window still supersedes the old in-window measurement.
        superseded = sa.exists().where(
            newer.user_id == row.user_id,
            newer.signal == row.signal,
            newer.source == row.source,
            newer.record_id == row.record_id,
            newer.revision > row.revision,
            newer.available_at <= query.as_of,
        )
        # Bound the scan by the indexed point or interval end. Apply exact point,
        # bucket and overnight rules with the same predicate as the replay reader.
        measured = sa.func.coalesce(row.end_at, row.start_at)
        fields = [getattr(row, key) for key in WearableReading.model_fields if key != "subject_id"]
        statement = sa.select(*fields).where(
            row.user_id == self.owner,
            row.signal.in_(query.signals),
            row.available_at <= query.as_of,
            measured.between(query.start, query.end),
            ~superseded,
        )
        # Never fill a live gap with a fixture, or read previously imported live
        # records through a local-only snapshot job after a configuration change.
        if self.google_only is not None:
            statement = statement.where(
                row.source == GOOGLE_WEARABLES_SOURCE
                if self.google_only
                else row.source != GOOGLE_WEARABLES_SOURCE
            )
        readings = (
            WearableReading(subject_id=query.subject_id, **record)
            for record in self.session.execute(statement).mappings()
        )
        visible = (reading for reading in readings if query.in_window(reading))
        return tuple(sorted(visible, key=lambda item: (item.start_at, item.identity)))
