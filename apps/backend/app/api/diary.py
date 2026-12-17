from collections.abc import Generator
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.dependencies import get_diary_service
from app.schemas.diary import CheckIn, Correction, DiaryEntry, DiarySummary, WatchCoverage
from app.schemas.diary_snapshot import DiarySnapshot, SnapshotExport, SnapshotPair, WatchReadings
from app.schemas.pilot import PilotExport, PilotStatus, StartPilot
from app.schemas.prompts import PromptReceipt, PromptReport, PromptSync
from app.schemas.rating_export import RatingExport, RatingSelection
from app.services.diary_service import (
    DiaryConflict,
    DiaryService,
    InvalidCorrection,
    InvalidSummaryRange,
    MissingEntry,
    QuestionnaireUnavailable,
)
from app.services.pilot import PilotConflict


def diary_errors() -> Generator[None]:
    try:
        yield
    except MissingEntry as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (DiaryConflict, PilotConflict) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (InvalidCorrection, InvalidSummaryRange) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except QuestionnaireUnavailable as exc:
        raise HTTPException(
            status_code=503, detail="The original questionnaire definition is unavailable."
        ) from exc


router = APIRouter(prefix="/diary", tags=["diary"], dependencies=[Depends(diary_errors)])
Diary = Annotated[DiaryService, Depends(get_diary_service)]


@router.post("", status_code=status.HTTP_201_CREATED)
def submit(payload: CheckIn, diary: Diary) -> DiaryEntry:
    return diary.submit(payload)


@router.get("")
def history(
    diary: Diary, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)
) -> list[DiaryEntry]:
    return diary.history(limit, offset)


def _range_end(
    end_date: Annotated[str, Query(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")],
) -> date:
    try:
        return date.fromisoformat(end_date)
    except ValueError as exc:
        raise InvalidSummaryRange("Use a valid YYYY-MM-DD date.") from exc


RangeEnd = Annotated[date, Depends(_range_end)]
RangeDays = Literal["7", "14", "30"]
RangeZone = Annotated[str, Query(min_length=1, max_length=100)]


@router.get("/summary")
def summary(
    diary: Diary, end_date: RangeEnd, days: RangeDays, time_zone: RangeZone
) -> DiarySummary:
    """Return all synced observations in the requested zone through end_date inclusive."""
    return diary.summary(end_date=end_date, days=int(days), time_zone=time_zone)


@router.get("/watch-coverage")
def watch_coverage(
    diary: Diary, end_date: RangeEnd, days: RangeDays, time_zone: RangeZone
) -> WatchCoverage:
    """Count original saved watch readings separately from answers and later syncs."""
    return diary.watch_coverage(end_date=end_date, days=int(days), time_zone=time_zone)


@router.post("/ratings/export")
def export_ratings(selection: RatingSelection, diary: Diary) -> RatingExport:
    """Return selected current ratings and the instruments used, without notes or sensor data."""
    return diary.export_ratings(selection.entry_ids)


@router.get("/snapshots/latest")
def latest_snapshot(diary: Diary) -> DiarySnapshot | None:
    """Read the latest non-legacy check-in's snapshot, including pending or unavailable results."""
    return diary.latest_snapshot()


@router.get("/readings/latest")
def latest_readings(diary: Diary) -> WatchReadings | None:
    """Return saved watch readings for the most recent non-legacy check-in."""
    return diary.latest_readings()


@router.post("/snapshots/export")
def export_snapshots(selection: RatingSelection, diary: Diary) -> SnapshotExport:
    """Export selected sensor views separately from ratings, notes and provider identifiers."""
    return diary.export_snapshots(selection.entry_ids)


@router.get("/{entry_id}")
def detail(entry_id: UUID, diary: Diary) -> DiaryEntry:
    return diary.get(entry_id)


@router.get("/{entry_id}/snapshot")
def snapshot(entry_id: UUID, diary: Diary) -> DiarySnapshot:
    """Read the stored wearable measurements for this check-in without triggering a sync."""
    return diary.snapshot(entry_id)


@router.get("/{entry_id}/readings")
def readings(entry_id: UUID, diary: Diary) -> WatchReadings:
    """Return local readings and per-signal progress without requesting a sync."""
    return diary.readings(entry_id)


@router.get("/{entry_id}/snapshots")
def snapshots(entry_id: UUID, diary: Diary) -> SnapshotPair:
    """Compare readings available at check-in with the separately finalized follow-up."""
    return diary.snapshots(entry_id)


@router.patch("/{entry_id}")
def correct(entry_id: UUID, patch: Correction, diary: Diary) -> DiaryEntry:
    return diary.correct(entry_id, patch)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(entry_id: UUID, diary: Diary) -> None:
    diary.delete(entry_id)


@router.post("/prompts/{prompt_id}/skip", status_code=status.HTTP_204_NO_CONTENT)
def skip(prompt_id: UUID, diary: Diary) -> None:
    diary.skip(prompt_id)


@router.post("/prompts/sync")
def sync_prompts(batch: PromptSync, diary: Diary) -> PromptReceipt:
    """Register schedules, optional observed events and a device clock comparison."""
    return diary.sync_prompts(batch)


@router.get("/prompts/report")
def review_prompts(diary: Diary) -> PromptReport:
    """Review per-window opportunities and timing, independent of mood ratings."""
    return diary.review_prompts()


@router.get("/pilot/current")
def current_pilot(diary: Diary) -> PilotStatus | None:
    return diary.current_pilot()


@router.post("/pilot/start")
def start_pilot(plan: StartPilot, diary: Diary) -> PilotStatus:
    return diary.start_pilot(plan)


@router.post("/pilot/{pilot_id}/stop")
def stop_pilot(pilot_id: UUID, diary: Diary) -> PilotStatus:
    return diary.stop_pilot(pilot_id)


@router.get("/pilot/{pilot_id}/export")
def export_pilot(pilot_id: UUID, diary: Diary) -> PilotExport:
    return diary.export_pilot(pilot_id)
