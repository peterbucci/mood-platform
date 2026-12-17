"""Synthetic v4 responses only. No live OAuth credentials or wearable records."""

import logging
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call
from uuid import uuid4

import httpx
import pytest
from app.db.models import GoogleHealthConnection
from app.repositories.google_health_repository import GoogleHealthRepository
from app.schemas.wearable import WearableQuery, WearableReading
from app.services.encryption_service import EncryptionService
from app.services.fitbit_data_client import StaticFitbitPayloadClient
from app.services.google_health_provider import GoogleHealthProvider, TokenGrant
from app.services.google_health_readings import SOURCE, GoogleHealthReader, ReadFailure
from app.services.google_health_service import GoogleHealthService
from cryptography.fernet import Fernet

OWNER = uuid4()
START = datetime(2026, 12, 16, tzinfo=UTC)
END = START + timedelta(hours=1)
STEPS = {
    "steps": {
        "interval": {"startTime": "2026-12-16T00:00:00Z", "endTime": "2026-12-16T00:01:00Z"},
        "count": "12",
    }
}


def query(signal="steps"):
    return WearableQuery(
        subject_id=str(OWNER),
        signals={signal},
        start=START,
        end=END,
        as_of=END,
    )


@pytest.fixture
def auth():
    service = Mock(spec=GoogleHealthService)
    service.owner = OWNER
    service.run_read.side_effect = lambda signal, fetch, *, cancelled: fetch("synthetic-secret")
    return service


def test_replay_and_paginated_wearable_steps_share_contract(auth, caplog):
    caplog.set_level(logging.INFO)
    pages = iter(
        [
            {"dataPoints": [STEPS], "nextPageToken": "private-page"},
            {"nextPageToken": "private-next"},
            {
                "dataPoints": [
                    STEPS,
                    {
                        "steps": {
                            "interval": {
                                "startTime": "2026-12-16T00:59:00Z",
                                "endTime": "2026-12-16T01:00:00Z",
                            },
                            # Missing count on a measured interval is Google's true zero.
                        }
                    },
                ]
            },
        ]
    )
    requests = []

    def respond(request):
        assert request.url.host == "health.googleapis.com" and request.url.scheme == "https"
        assert request.url.path == "/v4/users/me/dataTypes/steps/dataPoints:reconcile"
        assert request.method == "GET" and not request.content
        assert request.headers["Authorization"] == "Bearer synthetic-secret"
        params = request.url.params
        assert params["dataSourceFamily"] == "users/me/dataSourceFamilies/google-wearables"
        assert params["filter"] == (
            'steps.interval.start_time >= "2026-12-16T00:00:00Z" AND '
            'steps.interval.start_time < "2026-12-16T01:00:00Z"'
        )
        requests.append(params.get("pageToken"))
        return httpx.Response(200, json=next(pages))

    reader = GoogleHealthReader(auth, transport=httpx.MockTransport(respond))
    assert reader.read(query().model_copy(update={"subject_id": "other"})) == ()
    readings = reader.read(query())
    assert requests == [None, "private-page", "private-next"]
    assert [c.args[0] for c in auth.run_read.call_args_list] == ["steps"] * 3
    replay = StaticFitbitPayloadClient(
        readings=[
            WearableReading(
                subject_id=str(OWNER),
                signal="steps",
                source=SOURCE,
                record_id=record_id,
                value=value,
                revision=1,
                unit="steps",
                start_at=start,
                end_at=start + timedelta(minutes=1),
                time_zone="UTC",
                available_at=END,
            )
            for record_id, start, value in [
                ("2026-12-16T00:00:00Z/2026-12-16T00:01:00Z", START, 12),
                ("2026-12-16T00:59:00Z/2026-12-16T01:00:00Z", END - timedelta(minutes=1), 0),
            ]
        ]
    )
    assert readings == replay.read(query())
    for private in ("private-", "synthetic-secret", "steps.interval", "health.googleapis.com"):
        assert private not in caplog.text


def test_heart_rate_samples_keep_instant_precision_and_exclude_end(auth):
    def respond(request):
        assert request.url.path.endswith("/heart-rate/dataPoints:reconcile")
        assert "heart_rate.sample_time.physical_time" in request.url.params["filter"]
        points = [
            {"heartRate": {"sampleTime": {"physicalTime": stamp}, "beatsPerMinute": "77"}}
            for stamp in [
                "2026-12-16T01:00:00Z",
                "2026-12-16T00:00:01.321Z",
                "2026-12-16T01:00:00+01:00",
            ]
        ]
        return httpx.Response(200, json={"dataPoints": points})

    reader = GoogleHealthReader(auth, transport=httpx.MockTransport(respond))
    rows = reader.read(query("heart_rate"))
    assert [row.start_at for row in rows] == [START, START + timedelta(milliseconds=1321)]
    assert all((row.value, row.unit, row.end_at) == (77, "bpm", None) for row in rows)


def test_sleep_wake_boundary_and_manually_edited_sessions(auth):
    def session(index, **flags):
        return {
            "dataPointName": f"users/me/dataTypes/sleep/dataPoints/private-sleep-{index}",
            "sleep": {
                "interval": {
                    "startTime": "2026-12-15T17:00:00Z",
                    "endTime": "2026-12-16T01:00:00Z",
                },
                "metadata": {"mainSleep": True, "processed": True, **flags},
                "summary": {"minutesAsleep": "409", "minutesInSleepPeriod": "480"},
            },
        }

    def respond(request):
        assert request.url.path.endswith("/sleep/dataPoints:reconcile")
        params = request.url.params
        assert params["pageSize"] == "25"
        assert params["dataSourceFamily"].endswith("/google-wearables")
        assert params["filter"] == (
            'sleep.interval.end_time >= "2026-12-16T00:00:00.000001Z" AND '
            'sleep.interval.end_time < "2026-12-16T01:00:00.000001Z"'
        )
        provisional = session(4)
        del provisional["sleep"]["metadata"]["processed"]
        points = [
            session(1),
            session(2, manuallyEdited=True),
            session(3, processed=False),
            provisional,
        ]
        return httpx.Response(200, json={"dataPoints": points})

    reader = GoogleHealthReader(
        auth, transport=httpx.MockTransport(respond), time_zone="America/New_York"
    )
    (row,) = reader.read(query("sleep"))
    assert row.start_at < START and row.end_at == END and row.is_main_sleep
    assert (row.value, row.unit, row.time_zone) == (409, "minutes", "America/New_York")
    assert "private" not in row.record_id


@pytest.fixture
def granted_steps():
    repository = Mock(spec=GoogleHealthRepository)
    repository.owner = OWNER
    repository.is_demo.return_value = False
    row = GoogleHealthConnection(user_id=OWNER, status="disconnected", granted=[])
    repository.locked.side_effect = lambda **kwargs: nullcontext(row)
    provider = Mock(spec=GoogleHealthProvider)
    provider.authorization_url.side_effect = lambda state, verifier: state
    provider.exchange.return_value = TokenGrant("first", "refresh", 3600, frozenset({"steps"}))
    provider.refresh.return_value = TokenGrant("second", None, 3600, None)
    encryption = EncryptionService(encryption_key=Fernet.generate_key().decode())
    service = GoogleHealthService(repository, provider, encryption, mode="google_health")
    assert service.finish(service.start(), "code", None) == "partial"
    return service, provider


def test_partial_consent_and_reauthorization_with_real_grant_checks(granted_steps):
    service, provider = granted_steps
    respond = Mock(
        side_effect=[httpx.Response(401), httpx.Response(200, json={"dataPoints": [STEPS]})]
    )
    reader = GoogleHealthReader(service, transport=httpx.MockTransport(respond))
    with pytest.raises(ReadFailure) as failure:
        reader.read(query("sleep"))
    assert failure.value.reason == "denied"
    respond.assert_not_called()
    assert len(reader.read(query())) == 1
    provider.refresh.assert_called_once_with("refresh")
    assert [c.args[0].headers["Authorization"] for c in respond.call_args_list] == [
        "Bearer first",
        "Bearer second",
    ]


def test_cancellation_on_first_401_skips_refresh_and_repeat_get(granted_steps):
    service, provider = granted_steps
    respond = Mock(return_value=httpx.Response(401))
    reader = GoogleHealthReader(
        service, transport=httpx.MockTransport(respond), cancelled=lambda: respond.called
    )
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    assert failure.value.reason == "cancelled"
    respond.assert_called_once()
    provider.refresh.assert_not_called()


def test_transient_failure_then_throttling_retries_same_page_outside_auth(auth):
    pause = Mock()
    respond = Mock(
        side_effect=[
            httpx.ReadTimeout("private"),
            httpx.Response(429, headers={"Retry-After": "1"}),
            httpx.Response(200, json={}),
        ]
    )
    reader = GoogleHealthReader(auth, transport=httpx.MockTransport(respond), sleep=pause)
    assert reader.read(query()) == ()
    assert pause.call_args_list == [call(0.25), call(1)]
    assert auth.run_read.call_count == 3


@pytest.mark.parametrize(
    ("status", "body", "reason", "attempts"),
    [
        (403, {}, "denied", 1),
        (
            400,
            {"error": {"details": [{"reason": "UNSUPPORTED_DATA_TYPE_ACTION"}]}},
            "unsupported",
            1,
        ),
        (400, {"error": {"details": [{"reason": "ACCOUNT_NOT_LINKED"}]}}, "error", 1),
        (502, {}, "error", 3),
        (302, {}, "error", 1),
        (200, {"unknown": "private"}, "error", 1),
        (200, {"nextPageToken": 123}, "error", 1),
        (200, {"dataPoints": [{"steps": {"count": "private"}}]}, "error", 1),
        (200, {"dataPoints": [{"steps": dict(STEPS["steps"], count=None)}]}, "error", 1),
        (200, {"dataPoints": [STEPS, {"steps": dict(STEPS["steps"], count="15")}]}, "error", 1),
        (200, {"dataPoints": [STEPS], "nextPageToken": "private"}, "error", 2),
    ],
)
def test_no_partial_results_or_payload_leaks(auth, status, body, reason, attempts):
    respond = Mock(return_value=httpx.Response(status, json=body))
    reader = GoogleHealthReader(auth, transport=httpx.MockTransport(respond), sleep=Mock())
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    assert failure.value.reason == reason and respond.call_count == attempts
    assert "private" not in str(failure.value) and failure.value.__context__ is None


def test_cancel_after_first_page_does_not_return_partial_data(auth):
    respond = Mock(
        return_value=httpx.Response(200, json={"dataPoints": [STEPS], "nextPageToken": "a"})
    )
    reader = GoogleHealthReader(
        auth, transport=httpx.MockTransport(respond), cancelled=lambda: respond.called
    )
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    assert failure.value.reason == "cancelled" and respond.call_count == 1


def test_consent_withdrawn_after_first_page_discards_window(auth):
    respond = Mock(
        return_value=httpx.Response(200, json={"dataPoints": [STEPS], "nextPageToken": "a"})
    )
    auth.run_read.side_effect = lambda signal, fetch, *, cancelled: (
        None if respond.called else fetch("token")
    )
    reader = GoogleHealthReader(auth, transport=httpx.MockTransport(respond))
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    assert failure.value.reason == "denied" and respond.call_count == 1


@pytest.mark.parametrize(
    ("status", "header", "delay"),
    [
        (429, "600", timedelta(minutes=10)),
        (503, "Wed, 16 Dec 2026 01:30:00 GMT", timedelta(minutes=30)),
        (429, "private-header-value", None),
        (503, "9" * 100, None),
    ],
)
def test_long_retry_after_defers_to_worker(auth, status, header, delay, caplog):
    respond = Mock(return_value=httpx.Response(status, headers={"Retry-After": header}))
    reader = GoogleHealthReader(
        auth, transport=httpx.MockTransport(respond), sleep=pytest.fail, clock=lambda: END
    )
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    assert failure.value.reason == "error" and respond.call_count == 1
    assert failure.value.retry_after == delay
    assert "private" not in str(failure.value) + caplog.text
    assert failure.value.__context__ is None


def test_retry_date_uses_response_clock_and_preserves_final_delay(auth):
    pause = Mock()
    respond = Mock(
        side_effect=[
            httpx.Response(503, headers={"Retry-After": "Wed, 16 Dec 2026 00:59:00 GMT"}),
            httpx.Response(503, headers={"Retry-After": "Wed, 16 Dec 2026 01:00:02 GMT"}),
            httpx.Response(429, headers={"Retry-After": "1"}),
        ]
    )
    reader = GoogleHealthReader(
        auth, transport=httpx.MockTransport(respond), sleep=pause, clock=lambda: END
    )
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    assert pause.call_args_list == [call(0.25), call(2)]
    assert respond.call_count == 3 and failure.value.retry_after == timedelta(seconds=1)


@pytest.mark.parametrize("delay", [2, 1800])
def test_cancellation_during_request_preserves_retry_after(auth, delay):
    respond = Mock(return_value=httpx.Response(429, headers={"Retry-After": str(delay)}))
    reader = GoogleHealthReader(
        auth,
        transport=httpx.MockTransport(respond),
        cancelled=lambda: respond.called,
        sleep=pytest.fail,
    )
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    assert failure.value.reason == "error"
    assert failure.value.retry_after == timedelta(seconds=delay)
    respond.assert_called_once()


@pytest.mark.parametrize("throttled", [False, True])
def test_cancellation_during_retry_does_not_fetch_another_page(auth, throttled):
    pause = Mock()
    headers = {"Retry-After": "2"} if throttled else {}
    respond = Mock(return_value=httpx.Response(429, headers=headers))
    reader = GoogleHealthReader(
        auth, transport=httpx.MockTransport(respond), sleep=pause, cancelled=lambda: pause.called
    )
    with pytest.raises(ReadFailure) as failure:
        reader.read(query())
    if throttled:
        assert failure.value.reason == "error" and failure.value.retry_after == timedelta(seconds=2)
    else:
        assert failure.value.reason == "cancelled" and failure.value.retry_after is None
    assert respond.call_count == 1
