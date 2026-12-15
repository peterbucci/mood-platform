"""Apply the draft #136 timing limits separately from enrollment and sensor eligibility."""

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta

from app.schemas.prompts import Instant, PromptEvent, PromptReport, PromptRow, WindowCounts

START_LIMIT = timedelta(minutes=15)
DELIVERY_LIMIT = timedelta(minutes=10)
ANSWER_LIMIT = timedelta(minutes=2)
RECEIPT_LIMIT = timedelta(days=1)


class PromptFacts(PromptEvent):
    """Only timestamps, lifecycle facts and instrument identity enter this projection."""

    answered_at: Instant | None = None
    received_at: Instant | None = None
    skipped_at: Instant | None = None
    answer_version: str | None = None
    deleted: bool = False
    clock_quality: str | None = None
    clock_device_time: Instant | None = None
    clock_server_time: Instant | None = None


def _clock_exclusions(p: PromptFacts, start: datetime) -> list[str]:
    # A client flag alone cannot verify the clock. Use the original comparison on
    # this installation, never a sync performed after the observation.
    reasons = []
    if p.clock_quality == "suspect":
        reasons.append("clock_discontinuity")
    device, server = p.clock_device_time, p.clock_server_time
    if (
        device is None
        or server is None
        or not timedelta() <= start - server <= timedelta(days=1)
        or not timedelta() <= start - device <= timedelta(days=1)
    ):
        reasons.append("clock_unverified")
    elif abs(server - device) > timedelta(seconds=60):
        reasons.append("clock_offset")
    return reasons


def _seconds(start: datetime | None, end: datetime | None) -> float | None:
    return (end - start).total_seconds() if start and end else None


def review_prompt(p: PromptFacts, now: datetime) -> PromptRow:
    """Recompute after a delayed upload, retaining every original event time."""
    start, answer, receipt = p.started_at, p.answered_at, p.received_at
    deadline = p.scheduled_at + START_LIMIT
    if p.delivered_at and p.delivered_at >= p.scheduled_at:
        deadline = min(deadline, p.delivered_at + DELIVERY_LIMIT)
    expires = start + ANSWER_LIMIT if start else deadline
    reasons: list[str] = []

    if p.deleted:
        status = "deleted"
    elif p.cancelled_at:
        status = "cancelled"
    elif p.skipped_at:
        status = "skipped"
    elif start and answer and receipt:
        # A prompted entry is constrained to four explicit answers in both
        # the API and database. Later rating corrections cannot move these times.
        if start < p.scheduled_at:
            reasons.append("before_schedule")
        if start > p.scheduled_at + START_LIMIT:
            reasons.append("late_start")
        if p.delivered_at:
            if not p.scheduled_at <= p.delivered_at <= start:
                reasons.append("inconsistent_delivery")
            elif start - p.delivered_at > DELIVERY_LIMIT:
                reasons.append("late_after_delivery")
        if answer < start:
            reasons.append("answer_before_start")
        elif answer - start > ANSWER_LIMIT:
            reasons.append("late_answer")
        if receipt < answer:
            reasons.append("receipt_before_answer")
        elif receipt - answer > RECEIPT_LIMIT:
            reasons.append("late_receipt")
        status = "late" if any(r.startswith("late_") for r in reasons) else "completed"
        if p.answer_version != p.questionnaire_version:
            reasons.append("questionnaire_mismatch")
        reasons.extend(_clock_exclusions(p, start))
    elif now > expires:
        status = "incomplete" if start else "expired"
    else:
        status = "pending"

    if status not in {"completed", "late"}:
        reasons.append(status)
    return PromptRow(
        **p.model_dump(include=set(PromptEvent.model_fields)),
        status=status,
        expires_at=expires,
        skipped_at=p.skipped_at,
        answered_at=answer,
        received_at=receipt,
        time_to_start_seconds=_seconds(p.scheduled_at, start),
        delivery_to_start_seconds=_seconds(p.delivered_at, start),
        time_to_answer_seconds=_seconds(p.scheduled_at, answer),
        completion_seconds=_seconds(start, answer),
        timing_eligible=not reasons,
        exclusions=reasons,
    )


def timely(row: PromptRow) -> bool:
    """Submission delay and chronological consistency, separate from clock verification."""
    return row.status == "completed" and not {
        "before_schedule",
        "inconsistent_delivery",
        "answer_before_start",
        "receipt_before_answer",
    }.intersection(row.exclusions)


def prompt_report(facts: Iterable[Mapping], now: datetime) -> PromptReport:
    windows = [WindowCounts(window=n) for n in (1, 2, 3)]
    rows = [review_prompt(PromptFacts.model_validate(item), now) for item in facts]
    for row in rows:
        counts = windows[row.window - 1]
        if row.status == "deleted":
            continue
        if row.status == "cancelled":
            counts.cancelled += 1
            continue
        if row.status == "pending":
            counts.pending += 1
        # Do not dilute the response denominator with next week's opportunities.
        if row.scheduled_at > now:
            continue
        counts.scheduled += 1
        counts.delivered += row.delivered_at is not None
        counts.unknown_delivery += row.delivered_at is None
        counts.completed += row.status in {"completed", "late"}
        counts.late += row.status == "late"
        counts.timely += timely(row)
        counts.skipped += row.status == "skipped"
        counts.incomplete += row.status == "incomplete"
        counts.expired += row.status == "expired"
        counts.missing += row.status in {"expired", "incomplete"}
        counts.timing_eligible += row.timing_eligible
    return PromptReport(generated_at=now, windows=windows, rows=rows)
