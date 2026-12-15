"""Rehearse the private API-to-analysis boundary with a synthetic calendar."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from app import questionnaires
from app.schemas.pilot import StartPilot
from app.services import pilot
from pydantic import ValidationError

from research.measurement_pilot import analyze

ZONE = "America/New_York"
NOW = datetime(2026, 3, 5, 18, tzinfo=UTC)
DIGEST = questionnaires.registry.resolve("v1").sha256


def plan():
    return {
        "device_id": str(uuid4()),
        "consent": True,
        "time_zone": ZONE,
        "questionnaire_version": "v1",
        "preferences": {
            "seed": str(uuid4()),
            "enabled": True,
            "quietStart": "22:00",
            "quietEnd": "07:00",
            "windows": [
                {"enabled": True, "start": f"{hour:02}:00", "end": f"{hour + 1:02}:00"}
                for hour in (8, 12, 17)
            ],
        },
    }


@pytest.mark.parametrize("invalid", ["false", "disabled", "overlap", "quiet", "zone", "time"])
def test_rejects_implicit_consent_or_unusable_plan(invalid):
    data = plan()
    windows = data["preferences"]["windows"]
    if invalid == "false":
        data["consent"] = 1
    elif invalid == "disabled":
        windows[1]["enabled"] = False
    elif invalid == "overlap":
        windows[0]["end"] = "12:01"
    elif invalid == "quiet":
        data["preferences"]["quietEnd"] = "09:00"
    elif invalid == "time":
        windows[2]["end"] = "24:03"
    else:
        data["time_zone"] = "missing/zone"
    with pytest.raises(ValidationError):
        StartPilot.model_validate(data)


def test_fourteen_local_days_through_spring_clock_change_and_offline_review():
    enrolled = pilot.new_pilot(StartPilot.model_validate(plan()), NOW)
    enrolled.id = uuid4()
    assert enrolled.ends_at - enrolled.starts_at == timedelta(hours=335)
    assert pilot.status(enrolled, NOW).status == "scheduled"
    assert pilot.status(enrolled, enrolled.starts_at).elapsed_days == 0
    assert pilot.status(enrolled, enrolled.ends_at - timedelta(seconds=1)).elapsed_days == 13
    facts = []
    for day in range(14):
        for window, hour in enumerate((8, 12, 17), 1):
            due = enrolled.starts_at.astimezone(ZoneInfo(ZONE)) + timedelta(days=day, hours=hour)
            facts.append(
                {
                    "prompt_id": uuid4(),
                    "scheduled_at": due,
                    "window": window,
                    "time_zone": ZONE,
                    "questionnaire_version": "v1",
                    "answer_version": "v1",
                    "started_at": due + timedelta(minutes=1),
                    "answered_at": due + timedelta(seconds=72),
                    "received_at": due + timedelta(minutes=3),
                    "pleasantness": 1 + day % 7,
                    "energy": 2 + window,
                    "activation": 7 - window,
                    "stress": 1 + window,
                }
            )
    facts[-1]["time_zone"] = "America/Chicago"
    snapshot = pilot.export(enrolled, facts, enrolled.ends_at, DIGEST)
    summary = analyze(snapshot.model_dump(mode="json"))
    assert summary["overall"]["timely"] == 42
    assert summary["schedule_deviations"] == 1
    assert summary["delays"]["completion_seconds"]["median"] == 12
    assert all(summary["quantitative_checks"].values()) and summary["human_review_required"]
    with pytest.raises(pilot.PilotConflict, match="Multiple"):
        pilot.export(enrolled, [facts[0], facts[0]], enrolled.ends_at, DIGEST)
    with pytest.raises(pilot.PilotConflict, match="before consent"):
        pilot.export(
            enrolled,
            [facts[0] | {"started_at": NOW - timedelta(minutes=1)}],
            enrolled.ends_at,
            DIGEST,
        )
    with pytest.raises(pilot.PilotConflict, match="versions"):
        pilot.export(enrolled, [facts[0] | {"answer_version": "v2"}], enrolled.ends_at, DIGEST)
