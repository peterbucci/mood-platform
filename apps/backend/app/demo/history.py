"""Deterministic, fictional diary for the disposable walkthrough only."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import DiaryPrompt, MoodDeletion, MoodEntry, PromptSkip, User
from app.demo import OWNER_ID, require_demo_database
from app.demo.enrichment import enrich_entry
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import CheckIn
from app.schemas.predictors import VERSION

# Days before the newest entry, pleasantness, activation, energy, stress, emotions,
# watch scenario. Missing days have no row. A skipped question stays null.
_EXAMPLES = (
    (0, 2, 6, 2, 6, ("Anxious", "Tired"), "late"),
    (1, 6, 2, 6, 2, ("Motivated", "Relaxed"), "zero"),
    (2, None, 3, 2, None, ("Drained",), "gap"),
    (4, 6, 5, 6, 2, ("Cheerful",), "late"),
    (5, 4, 3, 5, 3, (), "full"),
    (7, 5, 4, 5, 3, ("Content",), "full"),
    (8, 3, 5, 3, 5, ("Nervous",), "full"),
    (9, 4, 4, 4, 3, (), "gap"),
    (11, 6, 6, 5, 1, ("Excited",), "full"),
    (12, 5, 2, None, 2, ("Calm",), "full"),
    (14, 4, 3, 4, 4, (), "zero"),
    (15, 3, 5, 4, 6, ("Stressed",), "full"),
    (16, 4, 4, 5, 3, (), "late"),
    (18, 7, 6, 6, 1, ("Happy",), "gap"),
    (19, 5, 4, 6, 2, ("Motivated",), "full"),
    (20, 5, 2, 4, 1, ("Peaceful",), "full"),
    (21, 3, None, 3, 4, ("Low",), "full"),
    (22, 4, 4, 4, 4, (), "full"),
    (23, 6, 5, 7, 2, ("Excited",), "full"),
    (25, 5, 3, 4, 2, (), "full"),
    (26, 2, 6, 3, 7, ("Overwhelmed",), "late"),
    (27, 3, 2, 2, 3, ("Tired",), "gap"),
    (30, 5, 4, 5, 2, ("Content",), "full"),
    (31, 6, 3, 6, 1, ("Relaxed",), "full"),
)
_PROMPTED = {5, 11, 18, 25}
_SKIPPED = (3, 10)


def _add_prompts(session: Session, owner_id: UUID, newest: datetime) -> None:
    for age in (*_SKIPPED, *_PROMPTED):
        prompt_id = uuid5(owner_id, f"prompt-{age}")
        action = newest - timedelta(days=age)
        session.add(
            DiaryPrompt(
                user_id=owner_id,
                prompt_id=prompt_id,
                questionnaire_version="v1",
                window_number=2,
                time_zone="UTC",
                scheduled_at=action - timedelta(minutes=1),
                delivered_at=action - timedelta(seconds=55),
                started_at=None if age in _SKIPPED else action,
            )
        )
        if age in _SKIPPED:
            session.add(PromptSkip(user_id=owner_id, prompt_id=prompt_id, skipped_at=action))


def seed_history(session: Session, *, owner_id: UUID, now: datetime) -> bool:
    """Populate one fresh demo in the caller's transaction. Never overwrite a session."""
    require_demo_database(session)
    if owner_id != OWNER_ID or now.utcoffset() is None:
        raise ValueError("Use the walkthrough owner and a timezone-aware clock.")
    if session.scalar(sa.select(User.id).where(User.id != owner_id).limit(1)):
        raise RuntimeError("The walkthrough cannot share a database with another owner.")
    session.execute(insert(User).values(id=owner_id).on_conflict_do_nothing())
    session.execute(sa.select(User.id).where(User.id == owner_id).with_for_update())
    # This marker survives edits and even deleting every check-in. Restarting the
    # server must never restore a deleted event. Only a new demo database resets it.
    if session.get(PromptSkip, (owner_id, uuid5(owner_id, f"prompt-{_SKIPPED[0]}"))):
        return False
    for model in (MoodEntry, MoodDeletion, DiaryPrompt, PromptSkip):
        if session.scalar(sa.select(model.user_id).limit(1)):
            raise RuntimeError("Refusing to seed an existing diary.")

    newest = now.astimezone(UTC).replace(second=0, microsecond=0) - timedelta(minutes=70)
    _add_prompts(session, owner_id, newest)
    legacy_at = newest - timedelta(hours=36)
    session.add(
        MoodEntry(
            id=uuid5(owner_id, "legacy"),
            user_id=owner_id,
            entry_at=legacy_at,
            created_at=legacy_at,
            label_category_key="calm",
            label_emotion="Peaceful",
        )
    )
    repo = DiaryRepository(session, owner_id)
    for age, pleasantness, activation, energy, stress, emotions, scenario in _EXAMPLES:
        observed = newest - timedelta(days=age)
        answer = CheckIn(
            client_event_id=uuid5(owner_id, f"day-{age}"),
            questionnaire_version="v1",
            source="prompt" if age in _PROMPTED else "personal",
            prompt_id=uuid5(owner_id, f"prompt-{age}") if age in _PROMPTED else None,
            time_zone="UTC",
            observed_at=observed,
            answered_at=observed + timedelta(seconds=12),
            pleasantness=pleasantness,
            activation=activation,
            energy=energy,
            stress=stress,
            emotions=list(emotions),
        )
        entry = MoodEntry(
            schema_version=1,
            entry_at=observed,
            created_at=answer.answered_at + timedelta(seconds=1),
            **answer.model_dump(exclude={"observed_at"}),
        )
        repo.add(entry, VERSION)
        session.flush()
        if not enrich_entry(
            session,
            owner_id=owner_id,
            entry_id=entry.id,
            observed_at=observed,
            now=now,
            scenario=scenario,
        ):
            raise RuntimeError("Could not enrich a synthetic check-in.")
    session.flush()
    return True
