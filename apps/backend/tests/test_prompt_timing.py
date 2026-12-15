"""Controlled-clock tests of the proposed delay checks, independent of enrollment."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.schemas.prompts import PromptSync
from app.services.prompt_report import PromptFacts, prompt_report, review_prompt
from pydantic import ValidationError

SCHEDULE = datetime(2026, 12, 15, 15, tzinfo=UTC)
START = SCHEDULE + timedelta(minutes=12)
ANSWER = START + timedelta(seconds=120)
CHECK = START - timedelta(hours=1)


def event(**changes: object) -> dict:
    return {
        "window": 1,
        "prompt_id": uuid4(),
        "scheduled_at": SCHEDULE,
        "time_zone": "America/New_York",
        "questionnaire_version": "v1",
        **changes,
    }


def completed(**changes: object) -> PromptFacts:
    values = event(
        started_at=START,
        answered_at=ANSWER,
        received_at=ANSWER + timedelta(hours=24),
        answer_version="v1",
        clock_server_time=CHECK,
        clock_device_time=CHECK - timedelta(seconds=60),
    )
    return PromptFacts.model_validate(values | changes)


def test_inclusive_thresholds_and_unknown_delivery_remain_measurements():
    now = ANSWER + timedelta(days=2)
    row = review_prompt(completed(), now)
    assert row.status == "completed" and row.timing_eligible and not row.exclusions
    assert row.time_to_start_seconds == 720
    assert row.time_to_answer_seconds == 840
    assert row.completion_seconds == 120
    assert row.delivered_at is row.delivery_to_start_seconds is None
    at_limit = completed(
        started_at=SCHEDULE + timedelta(minutes=15),
        delivered_at=SCHEDULE + timedelta(minutes=5),
        answered_at=SCHEDULE + timedelta(minutes=16),
    )
    row = review_prompt(at_limit, now)
    assert row.timing_eligible and row.delivery_to_start_seconds == 600


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"started_at": SCHEDULE - timedelta(seconds=1)}, "before_schedule"),
        ({"delivered_at": SCHEDULE - timedelta(seconds=1)}, "inconsistent_delivery"),
        ({"delivered_at": START + timedelta(seconds=1)}, "inconsistent_delivery"),
        ({"delivered_at": START - timedelta(seconds=601)}, "late_after_delivery"),
        ({"answered_at": ANSWER + timedelta(milliseconds=1)}, "late_answer"),
        ({"received_at": ANSWER - timedelta(seconds=1)}, "receipt_before_answer"),
        ({"received_at": ANSWER + timedelta(seconds=86401)}, "late_receipt"),
        ({"answer_version": "v2"}, "questionnaire_mismatch"),
        ({"clock_device_time": CHECK + timedelta(seconds=61)}, "clock_offset"),
        ({"clock_quality": "suspect"}, "clock_discontinuity"),
        ({"clock_quality": "trusted", "clock_server_time": None}, "clock_unverified"),
        ({"clock_server_time": START - timedelta(seconds=86401)}, "clock_unverified"),
        ({"clock_server_time": START + timedelta(seconds=1)}, "clock_unverified"),
    ],
)
def test_measurement_exclusions_never_remove_the_diary_response(changes, reason):
    row = review_prompt(completed(**changes), ANSWER + timedelta(days=2))
    assert not row.timing_eligible and reason in row.exclusions
    assert row.answered_at is not None and row.received_at is not None
    if reason.startswith("late_"):
        assert row.status == "late"


def test_negative_durations_never_count_as_timely_or_misclassify_receipt():
    records = [
        completed(answered_at=START - timedelta(seconds=1), received_at=START),
        completed(received_at=ANSWER - timedelta(seconds=1)),
    ]
    report = prompt_report([p.model_dump() for p in records], ANSWER)
    assert report.rows[0].exclusions == ["answer_before_start"]
    assert report.rows[1].exclusions == ["receipt_before_answer"]
    assert report.windows[0].timely == report.windows[0].timing_eligible == 0
    assert report.windows[0].completed == 2 and report.windows[0].late == 0


def test_dst_fold_measures_elapsed_instants_and_keeps_original_zone():
    # First and second occurrence of the same wall minute on the fall-back day.
    record = completed(
        scheduled_at="2026-11-01T01:30:00-04:00",
        started_at="2026-11-01T01:30:00-05:00",
        answered_at="2026-11-01T01:30:15-05:00",
        received_at="2026-11-01T06:30:17Z",
    )
    row = review_prompt(record, SCHEDULE)
    assert row.time_zone == "America/New_York"
    assert row.status == "late" and "late_start" in row.exclusions
    assert row.time_to_start_seconds == 3600 and row.completion_seconds == 15


def test_missed_cancelled_incomplete_and_disabled_windows_have_separate_counts():
    now = SCHEDULE + timedelta(hours=1)
    records = [
        event(),
        event(delivered_at=SCHEDULE, started_at=START),
        event(skipped_at=START),
        event(cancelled_at=CHECK),
        event(deleted=True),
        event(scheduled_at=now + timedelta(hours=1)),
        completed(received_at=ANSWER).model_dump(),
        completed(window=2, received_at=ANSWER, delivered_at=SCHEDULE).model_dump(),
    ]
    report = prompt_report(records, now)
    first, second, disabled = report.windows
    assert first.scheduled == 4 and first.delivered == 1 and first.unknown_delivery == 3
    assert first.missing == 2 and first.expired == first.incomplete == 1
    assert first.skipped == first.cancelled == first.pending == 1
    assert first.completed == first.timely == first.timing_eligible == 1
    assert second.late == second.completed == 1 and not second.timing_eligible
    assert not disabled.scheduled and not disabled.missing
    assert all(row.answered_at is None for row in report.rows[:6])
    assert all(not row.timing_eligible for row in report.rows[:6])


def test_prompt_is_pending_through_the_deadline_then_expires_without_inventing_answers():
    p = PromptFacts.model_validate(event(delivered_at=SCHEDULE + timedelta(seconds=5)))
    deadline = SCHEDULE + timedelta(minutes=10, seconds=5)
    assert review_prompt(p, deadline).status == "pending"
    missed = review_prompt(p, deadline + timedelta(microseconds=1))
    assert missed.status == "expired" and missed.expires_at == deadline
    assert missed.started_at is missed.answered_at is missed.received_at is None
    assert missed.time_to_start_seconds is missed.completion_seconds is None


@pytest.mark.parametrize(
    "changes",
    [
        {"scheduled_at": "2026-12-14T12:00:00"},
        {"started_at": 1_800_000_000},
        {"time_zone": "not-a-zone"},
        {"questionnaire_version": "v1000"},
        {"window": True},
        {"window": 4},
        {"energy": 4},
        {"received_at": SCHEDULE},
    ],
)
def test_sync_requires_registered_and_unambiguous_metadata_only(changes):
    with pytest.raises(ValidationError):
        PromptSync.model_validate({"device_time": SCHEDULE, "events": [event(**changes)]})


def test_sync_is_bounded_and_refuses_duplicate_ids_and_owner_override():
    sample = event()
    for fields in (
        {"events": [sample, sample]},
        {"events": [event() for _ in range(101)]},
        {"events": [], "owner_id": str(uuid4())},
    ):
        with pytest.raises(ValidationError):
            PromptSync.model_validate({"device_time": SCHEDULE, **fields})
