from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError

from app.db.models import MoodEntry
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import Answers, CheckIn, Correction, DiaryEntry


class MissingEntry(Exception):
    pass


class DiaryConflict(Exception):
    pass


class InvalidCorrection(Exception):
    pass


def _answers(row: MoodEntry) -> dict[str, object]:
    return {name: getattr(row, name) for name in Answers.model_fields}


def _submission(row: MoodEntry, answers: dict[str, object]) -> CheckIn:
    return CheckIn(
        client_event_id=row.client_event_id,
        questionnaire_version=row.questionnaire_version,
        observed_at=row.entry_at,
        answered_at=row.answered_at,
        time_zone=row.time_zone,
        source=row.source,
        prompt_id=row.prompt_id,
        clock_quality=row.clock_quality,
        **answers,
    )


def _view(row: MoodEntry) -> DiaryEntry:
    complete = all(
        field is not None for field in (row.pleasantness, row.activation, row.energy, row.stress)
    )
    if not row.schema_version:
        eligibility = "legacy"
    elif row.source == "retrospective":
        eligibility = "retrospective"
    elif not complete:
        eligibility = "incomplete"
    else:
        eligibility = "unevaluated"

    return DiaryEntry(
        id=row.id,
        client_event_id=row.client_event_id,
        schema_version=row.schema_version,
        questionnaire_version=row.questionnaire_version,
        observed_at=row.entry_at,
        answered_at=row.answered_at,
        received_at=row.created_at,
        source=row.source,
        prompt_id=row.prompt_id,
        clock_quality=row.clock_quality,
        time_zone=row.time_zone,
        revision=row.revision,
        revised_at=row.revised_at,
        label_category_key=row.label_category_key,
        label_emotion=row.label_emotion,
        complete=complete,
        eligibility=eligibility,
        **_answers(row),
    )


class DiaryService:
    def __init__(self, repository: DiaryRepository, extractor_version: str) -> None:
        self.repo = repository
        self.extractor_version = extractor_version

    def _find(self, entry_id: UUID) -> MoodEntry:
        row = self.repo.get(entry_id)
        if row is None:
            raise MissingEntry("Diary entry not found.")
        return row

    def get(self, entry_id: UUID) -> DiaryEntry:
        return _view(self._find(entry_id))

    def history(self, limit: int, offset: int) -> list[DiaryEntry]:
        return [_view(row) for row in self.repo.history(limit, offset)]

    def submit(self, payload: CheckIn) -> DiaryEntry:
        received_at = datetime.now(UTC)
        with self.repo.write():
            if self.repo.deleted(payload.client_event_id):
                raise DiaryConflict("This event has already been deleted.")
            existing = self.repo.by_event(payload.client_event_id)
            if existing is not None:
                original = (
                    _answers(existing)
                    if existing.revision == 1
                    else self.repo.original_answers(existing)
                )
                if _submission(existing, original) != payload:
                    raise DiaryConflict("This event ID belongs to a different submission.")
                # Replays acknowledge the original ID and times without undoing later edits.
                return _view(existing)
            if payload.prompt_id and (
                self.repo.skipped(payload.prompt_id) or self.repo.prompt_answered(payload.prompt_id)
            ):
                raise DiaryConflict("This prompt already has a response.")
            row = MoodEntry(
                schema_version=1,
                entry_at=payload.observed_at,
                created_at=received_at,
                **payload.model_dump(exclude={"observed_at"}),
            )
            self.repo.add(row, self.extractor_version)
            return _view(row)

    def correct(self, entry_id: UUID, patch: Correction) -> DiaryEntry:
        with self.repo.write():
            row = self._find(entry_id)
            if row.schema_version != 1:
                raise DiaryConflict("Legacy categories cannot be converted into ratings.")
            if row.revision != patch.expected_revision:
                raise DiaryConflict("The entry changed. Reload before editing.")
            changes = patch.model_dump(exclude={"expected_revision"}, exclude_unset=True)
            previous = _answers(row)
            try:
                _submission(row, previous | changes)
            except ValidationError as exc:
                raise InvalidCorrection("The correction would leave an invalid check-in.") from exc
            if any(previous[key] != value for key, value in changes.items()):
                at = datetime.now(UTC)
                self.repo.archive(row, previous, at)
                for field, value in changes.items():
                    setattr(row, field, value)
                row.revision += 1
                row.revised_at = at
            return _view(row)

    def delete(self, entry_id: UUID) -> None:
        with self.repo.write():
            self.repo.delete(self._find(entry_id))

    def skip(self, prompt_id: UUID) -> None:
        with self.repo.write():
            if self.repo.prompt_answered(prompt_id):
                raise DiaryConflict("This prompt was already answered.")
            if not self.repo.skipped(prompt_id):
                self.repo.skip(prompt_id)
