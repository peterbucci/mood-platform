from collections.abc import Collection, Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import questionnaires
from app.db.models import (
    DiaryPrompt,
    GoogleHealthConnection,
    MeasurementPilot,
    MoodCompletion,
    MoodDeletion,
    MoodEntry,
    MoodRevision,
    MoodSnapshot,
    PromptClockCheck,
    PromptSkip,
    QuestionnaireVersion,
    User,
    WearableSyncState,
)
from app.repositories.completion_repository import CompletionRepository
from app.schemas.predictors import COMPLETION_VERSION, VERSION
from app.schemas.wearable import Signal


class DiaryRepository:
    """All lookups, including work completion, are scoped to the authenticated owner."""

    def __init__(
        self,
        session: Session,
        owner: UUID,
        *,
        require_grant: bool = False,
        sync_enabled: bool = False,
    ) -> None:
        self.session = session
        self.owner = owner
        self.require_grant = require_grant
        self.sync_enabled = sync_enabled

    @contextmanager
    def write(self) -> Iterator[None]:
        # Serialize short writes per diary, including the first concurrent submission.
        # The lock covers cross-table decisions (skip vs answer, replay vs deletion).
        with self.session.begin():
            self.session.execute(insert(User).values(id=self.owner).on_conflict_do_nothing())
            self.session.execute(sa.select(User.id).where(User.id == self.owner).with_for_update())
            yield

    def get(self, entry_id: UUID) -> MoodEntry | None:
        return self.session.scalar(sa.select(MoodEntry).filter_by(user_id=self.owner, id=entry_id))

    def history(self, limit: int, offset: int) -> Sequence[MoodEntry]:
        return self.session.scalars(
            sa.select(MoodEntry)
            .filter_by(user_id=self.owner)
            .order_by(MoodEntry.entry_at.desc(), MoodEntry.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()

    def summary_rows(self, start: datetime, end: datetime) -> Sequence[sa.RowMapping]:
        """Read current revisions in event order using the owner and entry_at index."""
        e, q = MoodEntry, QuestionnaireVersion
        query = (
            sa.select(
                e.id,
                e.entry_at.label("observed_at"),
                e.revision,
                e.schema_version,
                e.questionnaire_version,
                q.definition_sha256,
                sa.func.coalesce(e.source, "legacy").label("source"),
                e.pleasantness,
                e.activation,
                e.energy,
                e.stress,
                e.label_category_key,
                e.label_emotion,
            )
            .outerjoin(q, q.version == e.questionnaire_version)
            .where(e.user_id == self.owner, e.entry_at >= start, e.entry_at < end)
            .order_by(e.entry_at, e.id)
        )
        return self.session.execute(query).mappings().all()

    def watch_coverage_rows(self, start: datetime, end: datetime) -> Iterable[sa.RowMapping]:
        """Read at most one supported original snapshot per check-in, including missing ones."""
        e, s = MoodEntry, MoodSnapshot
        query = (
            sa.select(
                e.schema_version,
                e.entry_at.label("cutoff"),
                (e.source == "retrospective").label("retrospective"),
                s.extractor_version,
                s.fulfilled_at,
                s.data,
            )
            .outerjoin(s, sa.and_(s.entry_id == e.id, s.extractor_version == VERSION))
            .where(
                e.user_id == self.owner,
                e.schema_version == 1,
                e.entry_at >= start,
                e.entry_at < end,
            )
            .execution_options(yield_per=100)
        )
        return self.session.execute(query).mappings()

    def latest_diary_entry_id(self) -> UUID | None:
        """Select by check-in time, regardless of snapshot presence or completion."""
        e = MoodEntry
        return self.session.scalar(
            sa.select(e.id)
            .where(e.user_id == self.owner, e.schema_version != 0)
            .order_by(e.entry_at.desc(), e.id.desc())
            .limit(1)
        )

    def questionnaire_hashes(self, versions: set[str]) -> dict[str, str]:
        releases = self.session.execute(
            sa.select(QuestionnaireVersion.version, QuestionnaireVersion.definition_sha256).where(
                QuestionnaireVersion.version.in_(versions)
            )
        )
        return dict(releases.all())

    def latest_pilot(self) -> MeasurementPilot | None:
        p = MeasurementPilot
        return self.session.scalar(
            sa.select(p)
            .where(p.user_id == self.owner)
            .order_by(p.consented_at.desc(), p.stopped_at.desc().nulls_first(), p.id.desc())
            .limit(1)
        )

    def pilot(self, pilot_id: UUID, *, for_export: bool = False) -> MeasurementPilot | None:
        query = sa.select(MeasurementPilot).filter_by(user_id=self.owner, id=pilot_id)
        # Serialize a private export with withdrawal without writing to the diary.
        if for_export:
            query = query.with_for_update(read=True)
        return self.session.scalar(query)

    def add_pilot(self, pilot: MeasurementPilot) -> None:
        pilot.user_id = self.owner
        self.session.add(pilot)
        self.session.flush()

    def first_day_prompts(
        self, device_id: UUID, start: datetime, end: datetime
    ) -> Sequence[DiaryPrompt]:
        p = DiaryPrompt
        return self.session.scalars(
            sa.select(p).where(
                p.user_id == self.owner,
                p.device_id == device_id,
                p.cancelled_at.is_(None),
                p.scheduled_at >= start,
                p.scheduled_at < end,
            )
        ).all()

    @staticmethod
    def _pilot_exclusion() -> sa.sql.expression.Exists:
        # Classify when reading, so out-of-order schedules, offline uploads, corrections
        # and withdrawal cannot silently make a pilot observation reusable.
        p, e, prompt = MeasurementPilot, MoodEntry, DiaryPrompt
        until = sa.func.least(p.ends_at, p.stopped_at)

        return (
            sa.exists()
            .where(
                p.user_id == e.user_id,
                until > p.starts_at,
                sa.or_(
                    *(
                        sa.and_(instant >= p.starts_at, instant < until)
                        for instant in (e.entry_at, e.answered_at, prompt.scheduled_at)
                    ),
                    # A late answer can arrive before its prompt sync. Fail closed until linked.
                    sa.and_(
                        e.prompt_id.is_not(None),
                        prompt.prompt_id.is_(None),
                        e.entry_at >= p.starts_at,
                    ),
                ),
            )
            .correlate(e, prompt)
        )

    def rating_rows(self, ids: Sequence[UUID]) -> Sequence[sa.RowMapping]:
        # One consistent read of current revisions. Avoid loading notes or optional context.
        return (
            self.session.execute(
                sa.select(
                    MoodEntry.id.label("entry_id"),
                    MoodEntry.revision,
                    MoodEntry.questionnaire_version,
                    MoodEntry.entry_at.label("observed_at"),
                    MoodEntry.pleasantness,
                    MoodEntry.activation,
                    MoodEntry.energy,
                    MoodEntry.stress,
                    self._pilot_exclusion().label("pilot_excluded"),
                )
                .outerjoin(
                    DiaryPrompt,
                    sa.and_(
                        DiaryPrompt.user_id == MoodEntry.user_id,
                        DiaryPrompt.prompt_id == MoodEntry.prompt_id,
                    ),
                )
                .where(MoodEntry.user_id == self.owner, MoodEntry.id.in_(ids))
                .order_by(MoodEntry.entry_at, MoodEntry.id)
            )
            .mappings()
            .all()
        )

    def by_event(self, event_id: UUID) -> MoodEntry | None:
        return self.session.scalar(
            sa.select(MoodEntry).filter_by(user_id=self.owner, client_event_id=event_id)
        )

    def deleted(self, event_id: UUID) -> bool:
        return self.session.get(MoodDeletion, (self.owner, event_id)) is not None

    def prompt_answered(self, prompt_id: UUID) -> bool:
        # A fresh client UUID must not resurrect a deleted response on a second tap.
        return bool(
            self.session.scalar(
                sa.select(
                    sa.exists().where(
                        MoodEntry.user_id == self.owner, MoodEntry.prompt_id == prompt_id
                    )
                    | sa.exists().where(
                        MoodDeletion.user_id == self.owner, MoodDeletion.prompt_id == prompt_id
                    )
                )
            )
        )

    def compare_clock(self, device_id: UUID, device_time: datetime, server_time: datetime) -> None:
        self.session.execute(
            insert(PromptClockCheck)
            .values(
                user_id=self.owner,
                device_id=device_id,
                device_time=device_time,
                server_time=server_time,
            )
            .on_conflict_do_nothing()
        )

    def prompts(self, ids: Sequence[UUID]) -> dict[UUID, DiaryPrompt]:
        prompts = self.session.scalars(
            sa.select(DiaryPrompt).where(
                DiaryPrompt.user_id == self.owner, DiaryPrompt.prompt_id.in_(ids)
            )
        )
        return {row.prompt_id: row for row in prompts}

    def add_prompt(self, prompt: DiaryPrompt) -> None:
        prompt.user_id = self.owner
        self.session.add(prompt)

    def _prompt_query(self) -> sa.Select:
        # The event and schedule can arrive in either order. A single snapshot
        # joins them without loading free text or raw device identifiers.
        p, e, clock = DiaryPrompt, MoodEntry, PromptClockCheck
        # On restart the saved check-in may reflect a later attempt. PostgreSQL
        # LEAST ignores NULLs, so a lone start from either source also works.
        first_start = sa.func.least(p.started_at, e.entry_at)
        comparison = (
            sa.select(clock.device_time, clock.server_time)
            .where(
                clock.user_id == self.owner,
                clock.device_id == p.device_id,
                e.entry_at.is_not(None),
                clock.server_time <= first_start,
            )
            .order_by(clock.server_time.desc(), clock.device_time.desc())
            .limit(1)
            .correlate(p, e)
            .lateral()
        )
        deleted = MoodDeletion.prompt_id.is_not(None)
        start = sa.case((deleted, None), else_=first_start)
        return (
            sa.select(
                p.prompt_id,
                p.window_number.label("window"),
                p.scheduled_at,
                p.time_zone,
                p.questionnaire_version,
                p.delivered_at,
                p.cancelled_at,
                start.label("started_at"),
                e.answered_at,
                e.created_at.label("received_at"),
                e.questionnaire_version.label("answer_version"),
                e.clock_quality,
                PromptSkip.skipped_at,
                deleted.label("deleted"),
                comparison.c.device_time.label("clock_device_time"),
                comparison.c.server_time.label("clock_server_time"),
            )
            .select_from(p)
            .outerjoin(e, sa.and_(e.user_id == p.user_id, e.prompt_id == p.prompt_id))
            .outerjoin(
                PromptSkip,
                sa.and_(PromptSkip.user_id == p.user_id, PromptSkip.prompt_id == p.prompt_id),
            )
            .outerjoin(
                MoodDeletion,
                sa.and_(MoodDeletion.user_id == p.user_id, MoodDeletion.prompt_id == p.prompt_id),
            )
            .outerjoin(comparison, sa.true())
            .where(p.user_id == self.owner)
        )

    def prompt_facts(
        self, pilot: MeasurementPilot | None = None, *, due_by: datetime | None = None
    ) -> Sequence[sa.RowMapping]:
        p, e = DiaryPrompt, MoodEntry
        query = self._prompt_query().order_by(p.scheduled_at, p.prompt_id)
        if pilot is not None:
            if due_by is None:
                raise ValueError("Pilot observations require a cutoff.")
            # Only the pilot projection may read ratings. Select exactly four numeric
            # values from revision one, never an entire revision or a private note.
            query = query.outerjoin(
                MoodRevision, sa.and_(MoodRevision.entry_id == e.id, MoodRevision.revision == 1)
            ).where(
                p.device_id == pilot.device_id,
                p.scheduled_at >= pilot.starts_at,
                p.scheduled_at < pilot.ends_at,
                p.scheduled_at <= due_by,
                p.cancelled_at.is_(None),
                MoodDeletion.prompt_id.is_(None),
            )
            for key in ("pleasantness", "activation", "energy", "stress"):
                query = query.add_columns(
                    sa.case(
                        (e.revision == 1, getattr(e, key)),
                        else_=MoodRevision.data[key].as_integer(),
                    ).label(key)
                )
        return self.session.execute(query).mappings().all()

    def skipped(self, prompt_id: UUID) -> bool:
        return self.session.get(PromptSkip, (self.owner, prompt_id)) is not None

    def skip(self, prompt_id: UUID) -> None:
        self.session.add(PromptSkip(user_id=self.owner, prompt_id=prompt_id))

    def add(self, row: MoodEntry, extractor_version: str) -> None:
        row.user_id = self.owner
        self.session.add(row)
        self.session.flush()
        # A durable intent in the same transaction. No provider calls or queue dependency.
        self.session.add(MoodSnapshot(entry_id=row.id, extractor_version=extractor_version))
        if extractor_version == VERSION and row.source != "retrospective":
            self.session.flush()
            CompletionRepository(self.session, self.owner).enqueue(
                row, require_grant=self.require_grant, sync_enabled=self.sync_enabled
            )

    def original_answers(self, row: MoodEntry) -> dict[str, object]:
        revision = self.session.get(MoodRevision, (row.id, 1))
        if revision is None:
            raise RuntimeError("Original diary revision is missing.")
        return revision.data

    def archive(self, row: MoodEntry, answers: dict[str, object], at: datetime) -> None:
        self.session.add(
            MoodRevision(entry_id=row.id, revision=row.revision, data=answers, replaced_at=at)
        )

    def delete(self, row: MoodEntry) -> None:
        if row.client_event_id is not None:
            self.session.add(
                MoodDeletion(
                    user_id=self.owner,
                    client_event_id=row.client_event_id,
                    entry_id=row.id,
                    prompt_id=row.prompt_id,
                )
            )
        self.session.delete(row)

    def manifest_current(self, revisions: dict[UUID, int]) -> bool:
        """A deleted, changed, excluded or foreign dependency invalidates a private export."""
        if not revisions:
            return False
        pairs = self.session.execute(
            sa.select(MoodEntry.id, MoodEntry.revision)
            .outerjoin(
                DiaryPrompt,
                sa.and_(
                    DiaryPrompt.user_id == MoodEntry.user_id,
                    DiaryPrompt.prompt_id == MoodEntry.prompt_id,
                ),
            )
            .where(
                MoodEntry.user_id == self.owner,
                MoodEntry.id.in_(revisions),
                ~self._pilot_exclusion(),
            )
        )
        return dict(pairs.all()) == revisions

    def prior_ratings(
        self,
        *,
        cutoff: datetime,
        target: questionnaires.Dimension,
        eligible_ids: Collection[UUID],
        questionnaire_version: str,
    ) -> Sequence[sa.RowMapping]:
        """Return one as-of value per earlier study response, newest observation first."""
        if target not in questionnaires.DIMENSIONS:
            raise ValueError("Unknown rating dimension.")
        e, r = MoodEntry, MoodRevision
        # The first revision replaced AFTER cutoff was still active at cutoff.
        # Its predecessor's replacement time is when this revision became available.
        archived = (
            sa.select(r.revision, r.data[target].as_integer().label("value"))
            .where(r.entry_id == e.id, r.replaced_at > cutoff)
            .order_by(r.revision)
            .limit(1)
            .correlate(e)
            .lateral()
        )
        revision = sa.func.coalesce(archived.c.revision, e.revision)
        available = sa.case((revision == 1, e.created_at), else_=r.replaced_at)
        value = sa.case(
            (archived.c.revision.is_not(None), archived.c.value), else_=getattr(e, target)
        )
        query = (
            self._prompt_query()
            .outerjoin(archived, sa.true())
            .outerjoin(r, sa.and_(r.entry_id == e.id, r.revision == revision - 1))
            .add_columns(
                e.id.label("entry_id"),
                e.entry_at.label("observed_at"),
                e.revision.label("current_revision"),
                revision.label("revision"),
                available.label("available_at"),
                value.label("value"),
            )
            .where(
                e.id.in_(eligible_ids),
                e.source == "prompt",
                e.questionnaire_version == questionnaire_version,
                e.entry_at < cutoff,
                e.answered_at < cutoff,
                e.created_at <= cutoff,
                available.between(e.created_at, cutoff),
                ~self._pilot_exclusion(),
            )
            .order_by(e.entry_at.desc(), e.id.desc())
        )
        return self.session.execute(query).mappings().all()

    def pending(self, version: str, limit: int = 25) -> Sequence[tuple[UUID, datetime, bool]]:
        """The worker uses the retrospective flag outside the sensor extractor."""
        return self.session.execute(
            sa.select(MoodEntry.id, MoodEntry.entry_at, MoodEntry.source == "retrospective")
            .join(MoodSnapshot, MoodEntry.id == MoodSnapshot.entry_id)
            .where(
                MoodEntry.user_id == self.owner,
                MoodSnapshot.extractor_version == version,
                MoodSnapshot.fulfilled_at.is_(None),
            )
            .order_by(MoodEntry.entry_at, MoodEntry.id)
            .limit(limit)
        ).all()

    def snapshot_rows(
        self, entry_id: UUID
    ) -> Sequence[
        tuple[int, datetime, bool, str | None, datetime | None, dict[str, object] | None]
    ]:
        """Keep entries without an intent visible and detect ambiguous versions in one read."""
        e, s = MoodEntry, MoodSnapshot
        return self.session.execute(
            sa.select(
                e.schema_version,
                e.entry_at,
                e.source == "retrospective",
                s.extractor_version,
                s.fulfilled_at,
                s.data,
            )
            .outerjoin(s, s.entry_id == e.id)
            .where(e.user_id == self.owner, e.id == entry_id)
            .limit(2)
        ).all()

    def watch_connection(self) -> tuple[str, UUID | None, list[str], datetime | None] | None:
        g = GoogleHealthConnection
        row = self.session.execute(
            sa.select(g.status, g.grant_id, g.granted, g.refresh_expires_at).where(
                g.user_id == self.owner
            )
        ).one_or_none()
        return tuple(row) if row else None

    def watch_sync_states(self) -> dict[Signal, str]:
        s = WearableSyncState
        return dict(
            self.session.execute(sa.select(s.signal, s.status).where(s.user_id == self.owner)).all()
        )

    def snapshot_pairs(self, ids: Sequence[UUID]) -> Sequence[sa.RowMapping]:
        """One consistent read. Include entries without either view, never select answers."""
        e, s, c = MoodEntry, MoodSnapshot, MoodCompletion
        return (
            self.session.execute(
                sa.select(
                    e.id.label("entry_id"),
                    e.revision,
                    e.schema_version,
                    e.entry_at.label("cutoff"),
                    (e.source == "retrospective").label("retrospective"),
                    self._pilot_exclusion().label("pilot_excluded"),
                    s.extractor_version,
                    s.fulfilled_at,
                    s.data,
                    c.completion_version,
                    c.availability_cutoff,
                    c.finalized_at,
                    c.data.label("completed_data"),
                    c.preview,
                    c.granted,
                    c.grant_id,
                    c.request_signals,
                )
                .select_from(e)
                .outerjoin(s, sa.and_(s.entry_id == e.id, s.extractor_version == VERSION))
                .outerjoin(
                    c,
                    sa.and_(
                        c.entry_id == s.entry_id,
                        c.extractor_version == s.extractor_version,
                        c.completion_version == COMPLETION_VERSION,
                    ),
                )
                .outerjoin(
                    DiaryPrompt,
                    sa.and_(DiaryPrompt.user_id == e.user_id, DiaryPrompt.prompt_id == e.prompt_id),
                )
                .where(e.user_id == self.owner, e.id.in_(ids))
                .order_by(e.entry_at, e.id)
            )
            .mappings()
            .all()
        )

    def completed_snapshot(
        self, entry_id: UUID, version: str
    ) -> tuple[datetime, bool, dict[str, object]] | None:
        rows = self.real_time_snapshots([entry_id], version=version)
        if not rows:
            return None
        (row,) = rows
        return row["cutoff"], row["retrospective"], row["data"]

    def real_time_snapshots(
        self, ids: Sequence[UUID], *, version: str = VERSION
    ) -> Sequence[sa.RowMapping]:
        """Read frozen inputs and join keys without answers, previews or late completions."""
        e, s = MoodEntry, MoodSnapshot
        query = (
            sa.select(
                e.id.label("entry_id"),
                e.revision,
                e.time_zone,
                e.entry_at.label("cutoff"),
                (e.source == "retrospective").label("retrospective"),
                s.data,
            )
            .join(s, e.id == s.entry_id)
            .outerjoin(
                DiaryPrompt,
                sa.and_(DiaryPrompt.user_id == e.user_id, DiaryPrompt.prompt_id == e.prompt_id),
            )
            .where(
                e.user_id == self.owner,
                e.id.in_(ids),
                e.schema_version == 1,
                s.extractor_version == version,
                s.fulfilled_at.is_not(None),
                ~self._pilot_exclusion(),
            )
        )
        return self.session.execute(query).mappings().all()

    def fulfill(self, entry_id: UUID, version: str, data: dict[str, object]) -> bool:
        """The worker commits this conditional update. A late job never inserts a row."""
        result = self.session.scalar(
            sa.update(MoodSnapshot)
            .where(
                MoodSnapshot.entry_id == entry_id,
                MoodSnapshot.extractor_version == version,
                MoodSnapshot.fulfilled_at.is_(None),
                MoodSnapshot.entry_id.in_(sa.select(MoodEntry.id).filter_by(user_id=self.owner)),
            )
            .values(fulfilled_at=datetime.now(UTC), data=data)
            .returning(MoodSnapshot.entry_id)
            .execution_options(synchronize_session=False)
        )
        return result is not None
