"""Replay two synthetic check-ins without a database, credentials or a running API."""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "backend"))

from app.schemas.wearable import UNITS, Signal, WearableQuery, WearableReading  # noqa: E402
from app.services.fitbit_data_client import StaticFitbitPayloadClient, WearableReader  # noqa: E402

SUBJECT = "synthetic-owner"
ZONE = ZoneInfo("America/New_York")


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 1, 15, hour, minute, tzinfo=ZONE).astimezone(UTC)


def fixture(*, on_time: bool) -> tuple[WearableReading, ...]:
    def reading(
        record_id: str,
        signal: Signal,
        value: float | None,
        start: datetime,
        available: datetime,
        *,
        end: datetime | None = None,
        revision: int = 1,
        main_sleep: bool | None = None,
    ) -> WearableReading:
        return WearableReading(
            subject_id=SUBJECT,
            source="synthetic-watch",
            record_id=record_id,
            revision=revision,
            signal=signal,
            start_at=start,
            end_at=end,
            available_at=available,
            time_zone=ZONE.key,
            unit=UNITS[signal],
            value=value,
            missing_reason="gap" if value is None else None,
            is_main_sleep=main_sleep,
        )

    return (
        reading(
            "night",
            "sleep",
            450,
            at(23) - timedelta(days=1),
            at(7, 5),
            end=at(7),
            main_sleep=True,
        ),
        reading("still", "steps", 0, at(9, 49), at(9, 50), end=at(9, 50)),
        reading("morning", "steps", 12, at(9, 50), at(9, 51), end=at(9, 51)),
        reading("pulse", "heart_rate", 72, at(9, 52), at(9, 53)),
        reading("gap", "heart_rate", None, at(9, 53), at(9, 54), end=at(9, 54)),
        reading("late", "heart_rate", 86, at(9, 55), at(9, 56) if on_time else at(10, 2)),
        # An overlapping sync repeats a measurement, then corrects the step count.
        reading("pulse", "heart_rate", 72, at(9, 52), at(10, 3)),
        reading("morning", "steps", 15, at(9, 50), at(10, 4), end=at(9, 51), revision=2),
        reading("spike", "heart_rate", 152, at(13, 50), at(13, 51)),
    )


def replay(reader: WearableReader, observed_at: datetime) -> dict:
    query = WearableQuery(
        subject_id=SUBJECT,
        signals=frozenset(UNITS),
        start=observed_at - timedelta(days=1),
        end=observed_at,
        as_of=observed_at,
    )
    return {
        "observed_at": query.model_dump(mode="json")["as_of"],
        "readings": [row.model_dump(mode="json") for row in reader.read(query)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--on-time",
        action="store_true",
        help="Make the 09:55 sample available at 09:56 instead of 10:02.",
    )
    args = parser.parse_args()
    reader = StaticFitbitPayloadClient(readings=fixture(on_time=args.on_time))
    print(json.dumps([replay(reader, at(hour)) for hour in (10, 14)], indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
