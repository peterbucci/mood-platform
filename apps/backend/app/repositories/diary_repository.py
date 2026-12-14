from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import (
    MoodDeletion,
    MoodEntry,
    MoodRevision,
    MoodSnapshot,
    PromptSkip,
    QuestionnaireVersion,
    User,
)


class DiaryRepository:
    """All lookups, including work completion, are scoped to the authenticated owner."""

    def __init__(self, session: Session, owner: UUID) -> None:
        self.session = session
        self.owner = owner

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

    def questionnaire_hashes(self, versions: set[str]) -> dict[str, str]:
        releases = self.session.execute(
            sa.select(QuestionnaireVersion.version, QuestionnaireVersion.definition_sha256).where(
                QuestionnaireVersion.version.in_(versions)
            )
        )
        return dict(releases.all())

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
        return (
            self.session.scalar(
                sa.select(MoodEntry.id).filter_by(user_id=self.owner, prompt_id=prompt_id)
            )
            is not None
        )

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
                    user_id=self.owner, client_event_id=row.client_event_id, entry_id=row.id
                )
            )
        self.session.delete(row)

    def manifest_current(self, revisions: dict[UUID, int]) -> bool:
        """A deleted, changed or foreign dependency invalidates a private export."""
        if not revisions:
            return False
        pairs = self.session.execute(
            sa.select(MoodEntry.id, MoodEntry.revision).where(
                MoodEntry.user_id == self.owner, MoodEntry.id.in_(revisions)
            )
        )
        return dict(pairs.all()) == revisions

    def pending(self, version: str, limit: int = 25) -> Sequence[tuple[UUID, datetime]]:
        """Only hand IDs and cutoffs to the extractor, never answers or free text."""
        return self.session.execute(
            sa.select(MoodEntry.id, MoodEntry.entry_at)
            .join(MoodSnapshot, MoodEntry.id == MoodSnapshot.entry_id)
            .where(
                MoodEntry.user_id == self.owner,
                MoodSnapshot.extractor_version == version,
                MoodSnapshot.fulfilled_at.is_(None),
            )
            .order_by(MoodEntry.entry_at, MoodEntry.id)
            .limit(limit)
        ).all()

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
