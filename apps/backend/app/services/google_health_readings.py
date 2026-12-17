"""Read one complete, reconciled Google Health v4 window for the authorized owner."""

import hashlib
import time
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Literal

import httpx

from app.schemas.wearable import (
    GOOGLE_WEARABLES_SOURCE,
    UNITS,
    Signal,
    WearableQuery,
    WearableReading,
)
from app.services.google_health_provider import ProviderError
from app.services.google_health_service import GoogleHealthDisabled, GoogleHealthService

SOURCE = GOOGLE_WEARABLES_SOURCE
_FAMILY = "users/me/dataSourceFamilies/google-wearables"
_FILTERS = {
    "steps": "steps.interval.start_time",
    "heart_rate": "heart_rate.sample_time.physical_time",
    "sleep": "sleep.interval.end_time",
}
_RETRYABLE = {408, 429, 500, 502, 503, 504}
_MAX_PAGES = 64
FailureReason = Literal["unsupported", "denied", "error", "cancelled"]


class ReadFailure(Exception):
    """Never expose provider response bodies, page tokens or exception details."""

    def __init__(
        self, reason: FailureReason = "error", *, retry_after: timedelta | None = None
    ) -> None:
        super().__init__("Google Health window unavailable.")
        self.reason = reason
        self.retry_after = retry_after


def _retry_delay(value: str, now: datetime) -> timedelta | None:
    """Retry-After can be seconds or a UTC HTTP date. Never propagate header text."""
    value = value.strip()
    try:
        if value.isascii() and value.isdigit():
            return timedelta(seconds=int(value))
        until = parsedate_to_datetime(value)
        if until.tzinfo is None:  # The older asctime HTTP date has no time zone.
            until = until.replace(tzinfo=UTC)
        return max(timedelta(), until - now)
    except (TypeError, ValueError, OverflowError):
        return None


def _iso(instant: datetime) -> str:
    return instant.isoformat().replace("+00:00", "Z")


def _parameters(query: WearableQuery, signal: Signal) -> dict[str, str]:
    field = _FILTERS[signal]
    # v4 filters are [start, end). Our sleep windows use (start, end] on wake time.
    delta = timedelta(microseconds=1 if signal == "sleep" else 0)
    start, end = _iso(query.start + delta), _iso(query.end + delta)
    return {
        "filter": f'{field} >= "{start}" AND {field} < "{end}"',
        "dataSourceFamily": _FAMILY,
        "pageSize": "25" if signal == "sleep" else "10000",
    }


def _instant(value: str) -> datetime:
    if not isinstance(value, str) or "T" not in value:
        raise ReadFailure()
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ReadFailure()
    return result.astimezone(UTC)


def _integer(value: object) -> int:
    # Google serializes int64 measurements as decimal strings.
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    if type(value) is int:
        return value
    raise ReadFailure()


def _reading(
    query: WearableQuery, signal: Signal, point: dict, time_zone: str
) -> WearableReading | None:
    main_sleep = None
    end = None
    if signal == "heart_rate":
        data = point["heartRate"]
        start = _instant(data["sampleTime"]["physicalTime"])
        value = _integer(data["beatsPerMinute"])
        if not 1 <= value <= 300:
            raise ReadFailure()
    else:
        data = point[signal]
        start = _instant(data["interval"]["startTime"])
        end = _instant(data["interval"]["endTime"])
        # Reconcile filters steps by the start. Do not ingest an unfinished bucket.
        if end > query.end:
            return None
        if signal == "steps":
            # v4 omits count for a measured on-wrist zero. An absent interval
            # remains a gap and an explicit null remains invalid.
            value = _integer(data.get("count", 0))
            if not 0 <= value <= 1_000_000:
                raise ReadFailure()
        else:
            metadata = data.get("metadata", {})
            # The wearable family excludes manual logs, but an automatic session
            # may subsequently have been edited by hand.
            if metadata.get("processed") is not True or metadata.get("manuallyEdited"):
                return None
            main_sleep = metadata.get("mainSleep", False)
            value = _integer(data["summary"]["minutesAsleep"])

    # Reconciled samples/buckets have no stable ID. Use the physical time slot
    # so a changed value is a new revision of the same observation. Named sleep
    # sessions retain identity even after a correction moves their boundaries.
    record_id = _iso(start) if end is None else f"{_iso(start)}/{_iso(end)}"
    if signal == "sleep" and (name := point.get("dataPointName")):
        record_id = hashlib.sha256(name.rsplit("/", 1)[-1].encode()).hexdigest()
    row = WearableReading(
        subject_id=query.subject_id,
        source=SOURCE,
        record_id=record_id,
        signal=signal,
        # The ingestion transaction assigns the durable revision and first receipt.
        revision=1,
        available_at=query.as_of,
        start_at=start,
        end_at=end,
        time_zone=time_zone,  # v4 reports offsets, so use the owner's configured IANA zone.
        value=value,
        unit=UNITS[signal],
        is_main_sleep=main_sleep,
    )
    return row if query.in_window(row) else None


def _check_status(response: httpx.Response) -> None:
    if response.status_code == 200:
        return
    if response.status_code in {401, 403}:
        raise ReadFailure("denied")
    if response.status_code in {404, 501}:
        raise ReadFailure("unsupported")
    if response.status_code == 400:
        details = response.json().get("error", {}).get("details", [])
        if any(
            item.get("reason")
            in {
                "INVALID_DATA_TYPE",
                "INVALID_PARENT_DATA_TYPE_COLLECTION",
                "INVALID_DATA_POINT_DATA_SOURCE_FAMILY",
                "UNSUPPORTED_DATA_TYPE_ACTION",
            }
            for item in details
        ):
            raise ReadFailure("unsupported")
    raise ReadFailure()


class GoogleHealthReader:
    def __init__(
        self,
        auth: GoogleHealthService,
        *,
        transport: httpx.BaseTransport | None = None,
        cancelled: Callable[[], bool] = lambda: False,
        sleep: Callable[[float], None] = time.sleep,
        time_zone: str = "UTC",
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._auth = auth
        self._transport = transport
        self._cancelled = cancelled
        self._sleep = sleep
        self._time_zone = time_zone
        self._clock = clock

    def _page(self, transport: httpx.BaseTransport, signal: Signal, params: dict[str, str]) -> dict:
        path = signal.replace("_", "-")
        url = f"https://health.googleapis.com/v4/users/me/dataTypes/{path}/dataPoints:reconcile"

        def fetch(token: str) -> httpx.Response:
            # Direct transport avoids Client's URL logging (including page tokens),
            # cookie persistence and redirects. Consume the body under the grant lock.
            try:
                request = httpx.Request(
                    "GET",
                    url,
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                    extensions={"timeout": httpx.Timeout(5.0).as_dict()},
                )
                with closing(transport.handle_request(request)) as response:
                    response.read()
                return response
            except (httpx.InvalidURL, httpx.StreamError, ValueError):
                # Keep auth's credential rotation commit even after a malformed response.
                pass
            raise httpx.ProtocolError("Invalid Health response.")

        retry_after = None
        for attempt in range(3):
            if self._cancelled():
                # An interrupted wait cannot release a provider's throttle on restart.
                if retry_after:
                    raise ReadFailure(retry_after=retry_after)
                raise ReadFailure("cancelled")
            retry_after = None
            delay = 0.25 * 2**attempt
            try:
                result = self._auth.run_read(signal, fetch, cancelled=self._cancelled)
            except (ProviderError, httpx.HTTPError):
                pass
            else:
                if result is None:
                    raise ReadFailure("cancelled" if self._cancelled() else "denied")
                if result.status_code not in _RETRYABLE:
                    _check_status(result)
                    page = result.json()
                    if not isinstance(page, dict) or "error" in page:
                        raise ReadFailure()
                    if page and "dataPoints" not in page and "nextPageToken" not in page:
                        raise ReadFailure()
                    return page
                # Return longer waits to the worker so the import lock can be released.
                if retry := result.headers.get("Retry-After"):
                    retry_after = _retry_delay(retry, self._clock())
                    if retry_after is None or retry_after > timedelta(seconds=2) or attempt == 2:
                        raise ReadFailure(retry_after=retry_after)
                    delay = max(delay, retry_after.total_seconds())
            if attempt < 2 and not self._cancelled():
                self._sleep(delay)
        raise ReadFailure()

    def read(self, query: WearableQuery) -> tuple[WearableReading, ...]:
        if query.subject_id != str(self._auth.owner) or not query.signals:
            return ()
        if len(query.signals) != 1 or query.end > query.as_of:
            raise ReadFailure()
        signal = next(iter(query.signals))
        rows: dict[str, WearableReading] = {}
        seen: set[str] = set()
        try:
            params = _parameters(query, signal)
            with self._transport or httpx.HTTPTransport(trust_env=False) as transport:
                for _ in range(_MAX_PAGES):
                    page = self._page(transport, signal, params)
                    points = page.get("dataPoints", [])
                    if not isinstance(points, list):
                        raise ReadFailure()
                    for point in points:
                        row = _reading(query, signal, point, self._time_zone)
                        if row is not None and rows.setdefault(row.record_id, row) != row:
                            raise ReadFailure()
                    if self._cancelled():
                        raise ReadFailure("cancelled")
                    token = page.get("nextPageToken", "")
                    if not isinstance(token, str) or token in seen:
                        raise ReadFailure()
                    if not token:
                        return tuple(sorted(rows.values(), key=lambda r: (r.start_at, r.identity)))
                    seen.add(token)
                    params["pageToken"] = token
        except GoogleHealthDisabled:
            raise ReadFailure("denied") from None
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
            # Drop malformed payloads and validation errors without retaining private data.
            pass
        raise ReadFailure()
