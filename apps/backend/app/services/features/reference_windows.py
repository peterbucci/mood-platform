"""Match the diary's completed minute windows by local clock on prior dates."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.schemas.predictors import WINDOW_MINUTES
from app.services.features.windows import completed_window


def _local(observed_at: datetime, time_zone: str) -> datetime:
    if observed_at.utcoffset() is None:
        raise ValueError("Use an offset-aware observation time.")
    try:
        zone = ZoneInfo(time_zone)
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Use an IANA time zone.") from exc
    return observed_at.astimezone(zone)


def _resolve(anchor: datetime) -> datetime | None:
    offset = anchor.utcoffset()

    def unique(point: datetime) -> bool:
        # ZoneInfo gives the two folds different offsets in both gaps and repeats.
        return (
            point.utcoffset() == offset and point.replace(fold=1 - point.fold).utcoffset() == offset
        )

    if not unique(anchor):
        return None
    start, end = completed_window(anchor, WINDOW_MINUTES)
    while start < end:
        if not unique(start.astimezone(anchor.tzinfo)):
            return None
        start += timedelta(minutes=1)
    return anchor.astimezone(UTC)


def usable_clock_window(observed_at: datetime, time_zone: str) -> bool:
    """Can this observation's clock window be matched unambiguously?"""
    return _resolve(_local(observed_at, time_zone)) is not None


def reference_windows(
    observed_at: datetime, time_zone: str, days: int
) -> tuple[datetime | None, ...]:
    """UTC anchors, yesterday first. Keep skipped dates in their original slots."""
    if days < 1:
        raise ValueError("Use a positive number of reference days.")
    local = _local(observed_at, time_zone)
    # Calendar arithmetic in the observation zone preserves wall time on 23/25-hour days.
    return tuple(_resolve(local - timedelta(days=i)) for i in range(1, days + 1))
