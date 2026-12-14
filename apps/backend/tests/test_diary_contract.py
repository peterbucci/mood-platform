from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.schemas.diary import CheckIn, Correction
from pydantic import ValidationError


def response(**changes):
    return CheckIn.model_validate(
        {
            "client_event_id": uuid4(),
            "observed_at": "2026-11-01T01:55:00-04:00",
            "answered_at": "2026-11-01T01:02:00-05:00",
            "time_zone": "America/New_York",
            "questionnaire_version": "v1",
            "source": "personal",
            "stress": 4,
            **changes,
        }
    )


def test_explicit_midpoint_and_fall_back():
    item = response(emotions=["Stressed", "Happy"])
    assert item.stress == 4 and item.pleasantness is None
    assert item.emotions == ["Happy", "Stressed"]
    assert not item.complete
    assert item.observed_at == datetime(2026, 11, 1, 5, 55, tzinfo=UTC)
    assert item.answered_at == datetime(2026, 11, 1, 6, 2, tzinfo=UTC)
    assert item.clock_quality == "unknown"
    assert response(stress=None, note="a detail").complete is False
    assert response(
        source="prompt", prompt_id=uuid4(), energy=7, pleasantness=1, activation=4
    ).complete


@pytest.mark.parametrize("field", ["pleasantness", "activation", "energy", "stress"])
@pytest.mark.parametrize("value", [-1, 0, 8, True, 1.0, 3.5, "4", ""])
def test_explicit_integer_only(field, value):
    with pytest.raises(ValidationError):
        response(**{field: value})


@pytest.mark.parametrize(
    "patch",
    [
        {"questionnaire_version": "v2"},
        {"time_zone": "Mars/Olympus"},
        {"observed_at": "2026-11-01T05:55:00"},
        {"answered_at": "2026-11-01T05:45:00Z"},
        {"observed_at": 1793512500},
        {"source": "prompt", "prompt_id": uuid4()},
        {"source": "prompt", "activation": 7, "energy": 1, "pleasantness": 3},
        {"source": "retrospective", "prompt_id": uuid4()},
        {"stress": None},
        {"user_id": uuid4()},
        {"received_at": "2026-11-01T06:02:00Z"},
        {"emotions": ["Calm", "Calm"]},
        {"emotions": ["Unlisted"]},
        {"location": "12 Maple St"},
        {"note": "  "},
        {"note": "before\x00after"},
        {"observed_at": "0001-01-01T00:00:00+04:00"},
    ],
)
def test_inconsistent_submissions(patch):
    with pytest.raises(ValidationError):
        response(**patch)


def test_correction_distinguishes_clear_from_omission():
    with pytest.raises(ValidationError):
        Correction(expected_revision=1, note="before\x00after")
    update = Correction(expected_revision=1, stress=None)
    assert update.model_dump(exclude_unset=True) == {"expected_revision": 1, "stress": None}
    for key in ["observed_at", "answered_at", "questionnaire_version", "client_event_id", "source"]:
        with pytest.raises(ValidationError):
            Correction(expected_revision=1, energy=4, **{key: "replacement"})
