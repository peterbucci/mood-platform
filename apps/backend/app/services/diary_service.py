from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from app import questionnaires
from app.db.models import DiaryPrompt, MoodEntry
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import (
    Answers,
    CheckIn,
    Correction,
    DiaryEntry,
    DiarySummary,
    DiarySummaryRow,
    WatchCoverage,
)
from app.schemas.diary_snapshot import (
    DiarySnapshot,
    DisplaySignals,
    SnapshotExport,
    SnapshotPair,
    WatchReadings,
)
from app.schemas.pilot import PilotExport, PilotStatus, StartPilot
from app.schemas.predictors import VERSION, PredictorSnapshot
from app.schemas.prompts import PromptReceipt, PromptReport, PromptSync
from app.schemas.rating_export import ExportedQuestionnaire, RatingExport, RatingRow
from app.services import pilot
from app.services.prompt_report import prompt_report
from app.services.snapshot_views import read_original_view, read_snapshot_pair
from app.services.watch_display import watch_readings


class MissingEntry(Exception):
    pass


class DiaryConflict(Exception):
    pass


class InvalidCorrection(Exception):
    pass


class InvalidSummaryRange(ValueError):
    pass


class QuestionnaireUnavailable(Exception):
    """The installed definition does not match the database release."""


def _summary_bounds(
    end_date: date, days: int, time_zone: str
) -> tuple[date, ZoneInfo, datetime, datetime]:
    if days not in (7, 14, 30):
        raise InvalidSummaryRange("Choose 7, 14 or 30 days.")
    try:
        zone = ZoneInfo(CheckIn.valid_zone(time_zone))
        start_date = end_date - timedelta(days=days - 1)
        # Convert both midnights separately. A local day can be 23 or 25 hours.
        start = datetime.combine(start_date, time.min, zone).astimezone(UTC)
        end = datetime.combine(end_date + timedelta(days=1), time.min, zone).astimezone(UTC)
    except (ValueError, OverflowError, OSError) as exc:
        raise InvalidSummaryRange("Use a valid local date range and IANA time zone.") from exc
    return start_date, zone, start, end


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
    def __init__(
        self,
        repository: DiaryRepository,
        extractor_version: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.repo = repository
        self.extractor_version = extractor_version
        self.clock = clock or (lambda: datetime.now(UTC))

    def _find(self, entry_id: UUID) -> MoodEntry:
        row = self.repo.get(entry_id)
        if row is None:
            raise MissingEntry("Diary entry not found.")
        return row

    def _releases(
        self, versions: set[str], *, hashes: dict[str, str] | None = None
    ) -> dict[str, questionnaires.Questionnaire]:
        """Verify once per batch, never substitute a different release for a missing one."""
        if not versions:
            return {}
        if hashes is None:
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

    def latest_snapshot(self) -> DiarySnapshot | None:
        entry_id = self.repo.latest_diary_entry_id()
        return self.snapshot(entry_id) if entry_id is not None else None

    def latest_readings(self) -> WatchReadings | None:
        entry_id = self.repo.latest_diary_entry_id()
        return self.readings(entry_id) if entry_id is not None else None

    def readings(self, entry_id: UUID) -> WatchReadings:
        rows = self.repo.snapshot_pairs([entry_id])
        if not rows:
            raise MissingEntry("Diary entry not found.")
        row = rows[0]
        if row["completion_version"] is None:
            return WatchReadings.model_validate(self.snapshot(entry_id), from_attributes=True)
        return watch_readings(row, self.repo, self.clock())

    def snapshot(self, entry_id: UUID) -> DiarySnapshot:
        rows = self.repo.snapshot_rows(entry_id)
        if not rows:
            raise MissingEntry("Diary entry not found.")
        schema, cutoff, retrospective, version, fulfilled_at, data = rows[0]
        unavailable = DiarySnapshot(entry_id=entry_id, cutoff=cutoff, status="unavailable")
        # The intent pins the extractor at submission. Never infer it from today's settings.
        if len(rows) != 1 or schema != 1 or not version:
            return unavailable
        if fulfilled_at is None and data is None:
            return DiarySnapshot(
                entry_id=entry_id,
                cutoff=cutoff,
                status="pending",
                extractor_version=VERSION if version == VERSION else None,
            )
        if version != VERSION or fulfilled_at is None:
            return unavailable
        try:
            stored = PredictorSnapshot.model_validate(data)
            stored.check_observation(cutoff, retrospective)
            signals = DisplaySignals.model_validate(stored.signals)
        except (ValueError, OverflowError):
            return unavailable

        return DiarySnapshot(
            entry_id=entry_id,
            cutoff=cutoff,
            status=signals.status(),
            extractor_version=stored.extractor_version,
            window_start=stored.window_start,
            window_end=stored.window_end,
            signals=signals,
        )

    def snapshots(self, entry_id: UUID) -> SnapshotPair:
        rows = self.repo.snapshot_pairs([entry_id])
        if not rows:
            raise MissingEntry("Diary entry not found.")
        # Project onto the narrower display contract before handing data to the route.
        return SnapshotPair.model_validate(read_snapshot_pair(rows[0]).model_dump())

    def export_snapshots(self, entry_ids: list[UUID]) -> SnapshotExport:
        rows = self.repo.snapshot_pairs(entry_ids)
        if len(rows) != len(entry_ids):
            raise MissingEntry("One or more diary entries were not found.")
        if any(row["pilot_excluded"] or row["schema_version"] != 1 for row in rows):
            raise DiaryConflict("Legacy, pilot or unresolved entries cannot enter sensor exports.")
        return SnapshotExport(rows=[read_snapshot_pair(row) for row in rows])

    def history(self, limit: int, offset: int) -> list[DiaryEntry]:
        rows = self.repo.history(limit, offset)
        releases = self._releases({v for row in rows if (v := row.questionnaire_version)})
        return [_view(row, releases) for row in rows]

    def summary(self, *, end_date: date, days: int, time_zone: str) -> DiarySummary:
        start_date, zone, start, end = _summary_bounds(end_date, days, time_zone)
        rows = self.repo.summary_rows(start, end)
        hashes = {
            row["questionnaire_version"]: row["definition_sha256"]
            for row in rows
            if row["questionnaire_version"] is not None
        }
        self._releases(set(hashes), hashes=hashes)
        return DiarySummary(
            start_date=start_date,
            end_date=end_date,
            time_zone=time_zone,
            rows=[
                DiarySummaryRow(**row, local_date=row["observed_at"].astimezone(zone).date())
                for row in rows
            ],
        )

    def watch_coverage(self, *, end_date: date, days: int, time_zone: str) -> WatchCoverage:
        start_date, _, start, end = _summary_bounds(end_date, days, time_zone)
        counts = WatchCoverage(start_date=start_date, end_date=end_date, time_zone=time_zone)
        for row in self.repo.watch_coverage_rows(start, end):
            counts.total += 1
            original = read_original_view(row)
            if original.status == "pending":
                counts.pending += 1
            if original.signals is not None:
                counts.steps += int(original.signals.steps.value is not None)
                counts.heart_rate += int(original.signals.heart_rate.value is not None)
                counts.sleep += int(original.signals.sleep.value is not None)
        return counts

    def export_ratings(self, entry_ids: list[UUID]) -> RatingExport:
        rows = self.repo.rating_rows(entry_ids)
        if len(rows) != len(entry_ids):
            raise MissingEntry("One or more diary entries were not found.")
        if any(row["pilot_excluded"] for row in rows):
            raise DiaryConflict("Pilot or unresolved prompt entries cannot enter rating exports.")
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
        received_at = self.clock()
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
                at = self.clock()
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

    def sync_prompts(self, batch: PromptSync) -> PromptReceipt:
        server_time = self.clock()
        conflicts: list[UUID] = []
        with self.repo.write():
            if batch.device_id is not None:
                self.repo.compare_clock(batch.device_id, batch.device_time, server_time)
            self._releases({event.questionnaire_version for event in batch.events})
            previous = self.repo.prompts([event.prompt_id for event in batch.events])
            for event in batch.events:
                row = previous.get(event.prompt_id)
                if row is None:
                    self.repo.add_prompt(
                        DiaryPrompt(
                            device_id=batch.device_id,
                            window_number=event.window,
                            **event.model_dump(exclude={"window"}),
                        )
                    )
                    continue
                if (
                    row.device_id != batch.device_id
                    or row.window_number != event.window
                    or row.time_zone != event.time_zone
                    or row.questionnaire_version != event.questionnaire_version
                    # Compare instants, including both folds of a repeated local minute.
                    or row.scheduled_at.astimezone(UTC) != event.scheduled_at
                ):
                    conflicts.append(event.prompt_id)
                    continue
                # Retries may be out of order. Preserve the earliest observed event,
                # and never turn an absence of evidence into a notification delivery.
                for field in ("delivered_at", "started_at", "cancelled_at"):
                    value = getattr(event, field)
                    original = getattr(row, field)
                    if value is not None and (original is None or value < original):
                        setattr(row, field, value)
        return PromptReceipt(server_time=server_time, conflicts=conflicts)

    def review_prompts(self) -> PromptReport:
        return prompt_report(self.repo.prompt_facts(), self.clock())

    def current_pilot(self) -> PilotStatus | None:
        current = self.repo.latest_pilot()
        return pilot.status(current, self.clock()) if current else None

    def start_pilot(self, plan: StartPilot) -> PilotStatus:
        with self.repo.write():
            now = self.clock()
            current = self.repo.latest_pilot()
            candidate = pilot.new_pilot(plan, now)
            if current and not current.stopped_at and now < current.ends_at:
                if (
                    current.device_id == candidate.device_id
                    and current.time_zone == candidate.time_zone
                    and current.preferences == candidate.preferences
                    and current.questionnaire_version == candidate.questionnaire_version
                    and current.protocol_version == candidate.protocol_version
                ):
                    return pilot.status(current, now)
                raise DiaryConflict("A pilot is already scheduled or in progress.")
            self._releases({plan.questionnaire_version})
            first = candidate.starts_at.astimezone(ZoneInfo(plan.time_zone))
            pilot.check_first_day(
                plan, self.repo.first_day_prompts(plan.device_id, first, first + timedelta(days=1))
            )
            self.repo.add_pilot(candidate)
            return pilot.status(candidate, now)

    def stop_pilot(self, pilot_id: UUID) -> PilotStatus:
        with self.repo.write():
            current = self.repo.pilot(pilot_id)
            if not current:
                raise MissingEntry("Pilot not found.")
            now = self.clock()
            if current.stopped_at is None:
                if now < current.consented_at:
                    raise DiaryConflict("Check server time before recording withdrawal.")
                current.stopped_at = now
            return pilot.status(current, now)

    def export_pilot(self, pilot_id: UUID) -> PilotExport:
        current = self.repo.pilot(pilot_id, for_export=True)
        if not current:
            raise MissingEntry("Pilot not found.")
        if current.stopped_at is not None:
            raise DiaryConflict("A withdrawn pilot cannot be exported.")
        now = self.clock()
        version = current.questionnaire_version
        release = self._releases({version})[version]
        return pilot.export(
            current, self.repo.prompt_facts(current, due_by=now), now, release.sha256
        )
