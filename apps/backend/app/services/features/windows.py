"""UTC boundaries shared by the diary extractor and timestamped legacy replay."""

from datetime import UTC, datetime, timedelta


def completed_window(cutoff: datetime, minutes: int) -> tuple[datetime, datetime]:
    if cutoff.utcoffset() is None or minutes < 1:
        raise ValueError("Use an offset-aware cutoff and a positive window.")
    end = cutoff.astimezone(UTC).replace(second=0, microsecond=0)
    return end - timedelta(minutes=minutes), end


def in_window(start_at: datetime, end_at: datetime | None, start: datetime, end: datetime) -> bool:
    """Compare normalized UTC instants. Never split a bucket across the cutoff."""
    if end_at is None:
        return start <= start_at < end
    return start <= start_at < end_at <= end
