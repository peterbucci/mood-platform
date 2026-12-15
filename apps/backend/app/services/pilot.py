"""Calendar, enrollment and private projection for the measurement pilot."""

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.db.models import DiaryPrompt, MeasurementPilot
from app.schemas.pilot import (
    PilotExport,
    PilotObservation,
    PilotPreferences,
    PilotRatings,
    PilotStatus,
    StartPilot,
)
from app.services.prompt_report import PromptFacts, review_prompt, timely

DAYS = 14
PROTOCOL = "1.0"


class PilotConflict(Exception):
    """The requested operation would silently change the scope of consent or the plan."""


def new_pilot(plan: StartPilot, now: datetime) -> MeasurementPilot:
    zone = ZoneInfo(plan.time_zone)
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    start = datetime.combine(tomorrow, time.min, zone)
    return MeasurementPilot(
        device_id=plan.device_id,
        protocol_version=PROTOCOL,
        questionnaire_version=plan.questionnaire_version,
        time_zone=plan.time_zone,
        preferences=plan.preferences.model_dump(mode="json", by_alias=True),
        consented_at=now,
        starts_at=start.astimezone(UTC),
        ends_at=(start + timedelta(days=DAYS)).astimezone(UTC),
    )


def status(pilot: MeasurementPilot, now: datetime) -> PilotStatus:
    zone = ZoneInfo(pilot.time_zone)
    first = pilot.starts_at.astimezone(zone).date()
    elapsed = (now.astimezone(zone).date() - first).days
    if pilot.stopped_at is not None:
        state = "stopped"
        elapsed = (pilot.stopped_at.astimezone(zone).date() - first).days
    elif now < pilot.starts_at:
        state = "scheduled"
    elif now >= pilot.ends_at:
        state = "finished"
    else:
        state = "active"
    return PilotStatus(
        id=pilot.id,
        status=state,
        time_zone=pilot.time_zone,
        first_day=first,
        last_day=first + timedelta(days=DAYS - 1),
        elapsed_days=max(0, min(elapsed, DAYS)),
        questionnaire_version=pilot.questionnaire_version,
    )


def check_first_day(plan: StartPilot, prompts: Iterable[DiaryPrompt]) -> None:
    zone = ZoneInfo(plan.time_zone)
    slots = []
    for p in prompts:
        if (
            p.time_zone != plan.time_zone
            or p.questionnaire_version != plan.questionnaire_version
            or p.started_at
            or p.delivered_at
            or not plan.preferences.allows(
                p.window_number, p.scheduled_at.astimezone(zone).strftime("%H:%M")
            )
        ):
            raise PilotConflict("Refresh the three reminder windows before starting.")
        slots.append(p.window_number)
    if sorted(slots) != [1, 2, 3]:
        raise PilotConflict("Sync one reminder for each of tomorrow's windows first.")


def export(
    pilot: MeasurementPilot, facts: Iterable[Mapping], now: datetime, digest: str
) -> PilotExport:
    """Export due opportunities without notes, device IDs, stable join keys or calendar dates."""
    current = status(pilot, now)
    if current.status == "stopped":
        raise PilotConflict("A withdrawn pilot cannot be exported.")
    zone = ZoneInfo(pilot.time_zone)
    preferences = PilotPreferences.model_validate(pilot.preferences)
    deviations = 0
    slots = set()
    rows = []
    for item in facts:
        p = PromptFacts.model_validate({k: item[k] for k in PromptFacts.model_fields if k in item})
        row = review_prompt(p, now)
        if row.status in {"deleted", "cancelled"}:
            continue
        if any(
            instant is not None and instant < pilot.consented_at
            for instant in (p.started_at, p.answered_at, p.received_at, p.skipped_at)
        ):
            raise PilotConflict("The reminder has activity before consent. Review privately.")
        if p.questionnaire_version != pilot.questionnaire_version or (
            p.answer_version and p.answer_version != pilot.questionnaire_version
        ):
            raise PilotConflict(
                "Questionnaire versions changed during this pilot. Review privately."
            )
        local = row.scheduled_at.astimezone(zone)
        day = (local.date() - current.first_day).days + 1
        if (day, row.window) in slots:
            raise PilotConflict("Multiple reminders in one pilot slot. Review the schedule.")
        slots.add((day, row.window))
        if p.time_zone != pilot.time_zone or not preferences.allows(
            row.window, local.strftime("%H:%M")
        ):
            deviations += 1
        ratings = None
        if row.status in {"completed", "late"}:
            ratings = PilotRatings(**{name: item[name] for name in PilotRatings.model_fields})
        rows.append(
            PilotObservation(
                day=day,
                window=row.window,
                status=row.status,
                delivered=row.delivered_at is not None,
                timely=timely(row),
                time_to_start_seconds=row.time_to_start_seconds,
                delivery_to_start_seconds=row.delivery_to_start_seconds,
                completion_seconds=row.completion_seconds,
                ratings=ratings,
            )
        )
    return PilotExport(
        protocol_version=pilot.protocol_version,
        questionnaire_version=pilot.questionnaire_version,
        questionnaire_sha256=digest,
        status=current.status,
        elapsed_days=current.elapsed_days,
        schedule_deviations=deviations,
        rows=rows,
    )
