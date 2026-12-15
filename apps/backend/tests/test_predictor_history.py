"""Synthetic prior answers are resolved at question start, independently of sensor jobs."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from app import questionnaires
from app.db.models import MeasurementPilot
from app.db.session import _session_factory
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import CheckIn, Correction
from app.schemas.prompts import PromptEvent, PromptSync
from app.services.diary_service import DiaryService
from app.services.features.history import History, HistorySource, history_at


def at(minutes: int) -> datetime:
    return datetime(2026, 1, 15, 9, tzinfo=UTC) + timedelta(minutes=minutes)


def submit(
    repo: DiaryRepository, observed: int, received: int, *, linked: bool = True, **changes
) -> UUID:
    prompt = uuid4() if changes.get("source", "prompt") == "prompt" else None
    if prompt and linked:
        event = PromptEvent(
            prompt_id=prompt,
            questionnaire_version="v1",
            time_zone="UTC",
            window=1,
            scheduled_at=at(observed),
        )
        DiaryService(repo, "synthetic", clock=lambda: at(-5)).sync_prompts(
            PromptSync(device_time=at(-5), device_id=uuid4(), events=[event])
        )
    entry = CheckIn.model_validate(
        {
            "client_event_id": uuid4(),
            "source": "prompt",
            "prompt_id": prompt,
            "observed_at": at(observed),
            "answered_at": at(observed + 1),
            "questionnaire_version": "v1",
            "time_zone": "UTC",
            "clock_quality": "trusted",
            "activation": 5,
            "energy": 3,
            "stress": 2,
            "pleasantness": 1,
            "note": "synthetic",
            **changes,
        }
    )
    return DiaryService(repo, "synthetic", clock=lambda: at(received)).submit(entry).id


def history(repo: DiaryRepository, minute: int, *ids: UUID) -> History:
    return history_at(
        repo, cutoff=at(minute), target="energy", eligible_ids=ids, questionnaire_version="v1"
    )


def test_history_replays_original_and_intermediate_values_after_edits_and_deletion(
    migrated_diary_database: str,
) -> None:
    with _session_factory()() as session:
        repo = DiaryRepository(session, uuid4())
        entry = submit(repo, 0, 10)
        with session.begin():
            before = history(repo, 15, entry)
            assert before.provenance == HistorySource(entry, 1, at(10), 1)
        DiaryService(repo, "synthetic", clock=lambda: at(30)).correct(
            entry, Correction(expected_revision=1, energy=4)
        )
        DiaryService(repo, "synthetic", clock=lambda: at(60)).correct(
            entry, Correction(expected_revision=2, energy=7)
        )
        with session.begin():
            assert history(repo, 9, entry).inputs.missing
            assert history(repo, 10, entry).inputs.previous_value == 3
            assert history(repo, 15, entry).inputs == before.inputs
            for minute, revision, receipt, value in [
                (15, 1, 10, 3),
                (30, 2, 30, 4),
                (75, 3, 60, 7),
            ]:
                result = history(repo, minute, entry)
                assert result.provenance == HistorySource(entry, revision, at(receipt), 3)
                assert result.inputs.model_dump() == {
                    "previous_value": value,
                    "age_hours": minute / 60,
                    "missing": False,
                }
            assert not repo.manifest_current({entry: 1})
            assert repo.manifest_current({entry: 3})
        DiaryService(repo, "synthetic").delete(entry)
        assert not repo.manifest_current({entry: 3})
        assert history(repo, 15, entry).inputs.missing


def test_history_requires_earlier_eligible_observations_in_this_study_and_owner(
    migrated_diary_database: str,
) -> None:
    with _session_factory()() as session:
        repo = DiaryRepository(session, uuid4())
        original = submit(repo, 0, 55)
        latest = submit(repo, 10, 12, energy=6)
        excluded = [
            submit(DiaryRepository(session, uuid4()), 13, 15),
            submit(repo, 14, 16, linked=False),
            submit(repo, 15, 17, source="personal"),
            submit(repo, 16, 18, source="retrospective"),
            submit(repo, 17, 19, clock_quality="suspect"),
            submit(repo, 18, 22, answered_at=at(21)),
            submit(repo, 25, 27),  # Inside the excluded pilot below.
            submit(repo, 40, 61),  # Received after cutoff.
            submit(repo, 59, 60),  # Answered exactly at cutoff.
            submit(repo, 60, 60, answered_at=at(60)),
        ]
        with repo.write():
            repo.add_pilot(
                MeasurementPilot(
                    device_id=uuid4(),
                    questionnaire_version="v1",
                    protocol_version="synthetic",
                    time_zone="UTC",
                    preferences={},
                    consented_at=at(19),
                    starts_at=at(20),
                    ends_at=at(30),
                )
            )
        assert history(repo, 60, *excluded, latest, original).inputs.previous_value == 6
        assert history(repo, 60, *excluded, original).inputs.previous_value == 3
        assert history(repo, 60, *excluded) == history(repo, 60)
        assert history(repo, 60).provenance is None


def test_history_rejects_free_text_bad_instruments_and_naive_cutoffs() -> None:
    repo = Mock(spec=DiaryRepository)
    args = dict(cutoff=at(60), target="note", eligible_ids=[uuid4()], questionnaire_version="v1")
    with pytest.raises(ValueError, match="dimension"):
        history_at(repo, **args)
    with pytest.raises(ValueError, match="offset-aware"):
        history_at(repo, **{**args, "cutoff": at(60).replace(tzinfo=None)})
    repo.questionnaire_hashes.return_value = {"v1": "wrong"}
    with pytest.raises(ValueError, match="definition"):
        history(repo, 60, uuid4())
    repo.prior_ratings.assert_not_called()
    repo.questionnaire_hashes.return_value = {"v1": questionnaires.registry.resolve("v1").sha256}
    repo.prior_ratings.return_value = []
    assert history(repo, 60, uuid4()).inputs.model_dump() == {
        "previous_value": None,
        "age_hours": None,
        "missing": True,
    }
