from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError

from app import questionnaires
from app.db.models import MoodEntry
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import Answers, CheckIn, Correction, DiaryEntry
from app.schemas.rating_export import ExportedQuestionnaire, RatingExport, RatingRow


class MissingEntry(Exception):
    pass


class DiaryConflict(Exception):
    pass


class InvalidCorrection(Exception):
    pass


class QuestionnaireUnavailable(Exception):
    """The installed definition does not match the database release."""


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


def _view(row: MoodEntry, releases: dict[str, questionnaires.Questionnaire]) -> DiaryEntry:
    release = releases[row.questionnaire_version] if row.questionnaire_version else None
    complete = release is not None and all(
        getattr(row, field) is not None for field in release.required_ratings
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

    def _releases(self, versions: set[str]) -> dict[str, questionnaires.Questionnaire]:
        """Verify once per batch, never substitute a different release for a missing one."""
        if not versions:
            return {}
        hashes = self.repo.questionnaire_hashes(versions)
        try:
            releases = {v: questionnaires.registry.resolve(v) for v in versions}
        except ValueError as exc:
            raise QuestionnaireUnavailable from exc
        if hashes != {v: item.sha256 for v, item in releases.items()}:
            raise QuestionnaireUnavailable
        return releases

    def get(self, entry_id: UUID) -> DiaryEntry:
        row = self._find(entry_id)
        version = row.questionnaire_version
        return _view(row, self._releases({version}) if version else {})

    def history(self, limit: int, offset: int) -> list[DiaryEntry]:
        rows = self.repo.history(limit, offset)
        releases = self._releases({v for row in rows if (v := row.questionnaire_version)})
        return [_view(row, releases) for row in rows]

    def export_ratings(self, entry_ids: list[UUID]) -> RatingExport:
        rows = self.repo.rating_rows(entry_ids)
        if len(rows) != len(entry_ids):
            raise MissingEntry("One or more diary entries were not found.")
        versions = {row["questionnaire_version"] for row in rows}
        if None in versions:
            raise DiaryConflict("Legacy categories have no numeric ratings to export.")
        releases = self._releases(versions)
        rule = questionnaires.registry.pooling_rule(versions)
        if len(versions) > 1 and rule is None:
            raise DiaryConflict("Export these questionnaire versions separately.")
        return RatingExport(
            questionnaires=[
                ExportedQuestionnaire(definition=item, sha256=item.sha256)
                for _, item in sorted(releases.items())
            ],
            pooling_rule=rule,
            rows=[
                RatingRow(**{**row, "observed_at": row["observed_at"].astimezone(UTC)})
                for row in rows
            ],
        )

    def submit(self, payload: CheckIn) -> DiaryEntry:
        received_at = datetime.now(UTC)
        with self.repo.write():
            if self.repo.deleted(payload.client_event_id):
                raise DiaryConflict("This event has already been deleted.")
            existing = self.repo.by_event(payload.client_event_id)
            if (
                existing is not None
                and existing.questionnaire_version != payload.questionnaire_version
            ):
                raise DiaryConflict("This event ID belongs to a different questionnaire.")
            releases = self._releases({payload.questionnaire_version})
            if existing is not None:
                original = (
                    _answers(existing)
                    if existing.revision == 1
                    else self.repo.original_answers(existing)
                )
                if _submission(existing, original) != payload:
                    raise DiaryConflict("This event ID belongs to a different submission.")
                # Replays acknowledge the original ID and times without undoing later edits.
                return _view(existing, releases)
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
            return _view(row, releases)

    def correct(self, entry_id: UUID, patch: Correction) -> DiaryEntry:
        with self.repo.write():
            row = self._find(entry_id)
            if row.schema_version != 1 or row.questionnaire_version is None:
                raise DiaryConflict("Legacy categories cannot be converted into ratings.")
            releases = self._releases({row.questionnaire_version})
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
            return _view(row, releases)

    def delete(self, entry_id: UUID) -> None:
        with self.repo.write():
            self.repo.delete(self._find(entry_id))

    def skip(self, prompt_id: UUID) -> None:
        with self.repo.write():
            if self.repo.prompt_answered(prompt_id):
                raise DiaryConflict("This prompt was already answered.")
            if not self.repo.skipped(prompt_id):
                self.repo.skip(prompt_id)
