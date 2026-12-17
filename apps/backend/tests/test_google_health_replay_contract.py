"""The same dated window selects the same readings in replay and paginated v4 data."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from app.schemas.wearable import Signal, WearableQuery, WearableReading
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from app.services.google_health_readings import GoogleHealthReader
from app.services.google_health_service import GoogleHealthService

END = datetime(2026, 1, 15, 10, tzinfo=UTC)
START = END - timedelta(minutes=30)
RECEIVED = END + timedelta(minutes=2)
ZONE = "America/New_York"


def point(signal: Signal, start: datetime, end: datetime | None) -> dict:
    if signal == "heart_rate":
        return {
            "heartRate": {"sampleTime": {"physicalTime": start.isoformat()}, "beatsPerMinute": "72"}
        }
    assert end is not None
    interval = {"startTime": start.isoformat(), "endTime": end.isoformat()}
    if signal == "steps":
        return {"steps": {"interval": interval, "count": "0"}}
    return {
        "sleep": {
            "interval": interval,
            "metadata": {"mainSleep": True, "processed": True},
            "summary": {"minutesAsleep": "410"},
        }
    }


@pytest.mark.parametrize(
    "signal, start, end, unit, value, record_id",
    [
        (
            "steps",
            END - timedelta(minutes=1),
            END,
            "steps",
            0,
            "2026-01-15T09:59:00Z/2026-01-15T10:00:00Z",
        ),
        ("heart_rate", START, None, "bpm", 72, "2026-01-15T09:30:00Z"),
        (
            "sleep",
            END - timedelta(hours=8),
            END,
            "minutes",
            410,
            "2026-01-15T02:00:00Z/2026-01-15T10:00:00Z",
        ),
    ],
)
def test_google_and_replay_agree_at_window_edges_and_late_receipt(
    signal: Signal, start: datetime, end: datetime | None, unit: str, value: int, record_id: str
) -> None:
    auth = Mock(spec=GoogleHealthService)
    auth.owner = uuid4()
    auth.run_read.side_effect = lambda name, operation, *, cancelled: operation("synthetic")
    # Points at the upper edge and intervals just outside the window must be excluded.
    shift = timedelta(minutes=30 if signal == "heart_rate" else -30)
    outside = point(signal, start + shift, end + shift if end else None)
    inside = point(signal, start, end)

    def respond(request: httpx.Request) -> httpx.Response:
        if "pageToken" not in request.url.params:
            return httpx.Response(200, json={"dataPoints": [outside], "nextPageToken": "second"})
        return httpx.Response(200, json={"dataPoints": [inside]})

    google = GoogleHealthReader(auth, transport=httpx.MockTransport(respond), time_zone=ZONE)
    query = WearableQuery(
        subject_id=str(auth.owner), signals={signal}, start=START, end=END, as_of=RECEIVED
    )
    # Replay the wider, unfiltered set to exercise the two readers independently.
    wider = query.model_copy(update={"start": START - timedelta(hours=1), "end": RECEIVED})
    rows = google.read(wider)
    assert len(rows) == 2
    replay = StaticFitbitPayloadClient(readings=rows)
    (row,) = google.read(query)
    assert replay.read(query) == (row,)
    assert row == WearableReading(
        subject_id=str(auth.owner),
        source="google-health:google-wearables",
        record_id=record_id,
        signal=signal,
        unit=unit,
        value=value,
        revision=1,
        start_at=start,
        end_at=end,
        available_at=RECEIVED,
        time_zone=ZONE,
        is_main_sleep=True if signal == "sleep" else None,
    )
    assert replay.read(query.model_copy(update={"as_of": END})) == ()
