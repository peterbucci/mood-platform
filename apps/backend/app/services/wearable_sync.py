"""Scheduled and check-in-triggered sync share one consent-scoped import per signal."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import UUID

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import WearableSyncState
from app.repositories.completion_repository import CompletionRepository, SyncDemand
from app.repositories.google_health_repository import GoogleHealthRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.predictors import WINDOW_MINUTES
from app.schemas.wearable import Signal, WearableQuery
from app.services.encryption_service import EncryptionService
from app.services.google_health_provider import GoogleHealthProvider
from app.services.google_health_readings import GoogleHealthReader, ReadFailure
from app.services.google_health_service import SIGNALS, GoogleHealthService

logger = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=15)
REQUEST_INTERVAL = timedelta(minutes=1)
DAY = timedelta(days=1)


def next_window(
    owner: UUID,
    signal: Signal,
    state: WearableSyncState | None,
    now: datetime,
    *,
    demand: SyncDemand | None = None,
) -> WearableQuery | None:
    if state:
        if state.retry_after and now < state.retry_after:
            return None
        # A check-in can expedite an ordinary successful poll. It cannot shorten
        # the backoff after a failure, denied scope or unsupported signal.
        expedited = demand and demand.requested and state.status in {"ok", "absent"}
        interval = REQUEST_INTERVAL if expedited else INTERVAL
        if now < state.last_attempt_at + interval:
            return None
    # Keep completed UTC minutes stable across retries. Catch up a day at a time
    # after an outage. Include late arrivals and corrections in overlapping reads.
    end = now.replace(second=0, microsecond=0)
    checkpoint = state.through if state else None
    if checkpoint is None:
        start = end - (10 * DAY if signal == "sleep" else DAY)
    else:
        if checkpoint >= end:
            return None
        start = checkpoint - (2 * DAY if signal == "sleep" else timedelta(hours=6))
        end = min(end, checkpoint + DAY)
    if demand:
        # An offline upload can be older than the usual six-hour overlap.
        # Active jobs are bounded by the original 24-hour deadline.
        earliest = demand.earliest.astimezone(UTC).replace(second=0, microsecond=0)
        start = min(
            start, earliest - (DAY if signal == "sleep" else timedelta(minutes=WINDOW_MINUTES))
        )
    return WearableQuery(
        subject_id=str(owner), signals=frozenset({signal}), start=start, end=end, as_of=now
    )


class WearableSync:
    def __init__(
        self,
        factory: sessionmaker[Session],
        owner: UUID,
        provider: GoogleHealthProvider,
        encryption: EncryptionService,
        *,
        time_zone: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._factory = factory
        self._owner = owner
        self._provider = provider
        self._encryption = encryption
        self._time_zone = time_zone
        self._clock = clock
        self._transport = transport
        self._wake = Event()

    def wake(self) -> None:
        """Wake this worker promptly. Database intents survive a missed wake or restart."""
        self._wake.set()

    def run_forever(self, stop: Event) -> None:
        while not stop.is_set():
            self._wake.clear()
            self.run_once(stop)
            if not stop.is_set():
                self._wake.wait(60)

    def run_once(self, stop: Event) -> None:
        for signal in SIGNALS:
            if stop.is_set():
                break
            try:
                self._sync(signal, stop)
            except Exception:
                # The failed transaction has rolled back. Do not log data, filter
                # parameters or database/transport diagnostics. Retry on a later poll.
                logger.warning("Wearable sync interrupted. Check the server and database.")

    def _sync(self, signal: Signal, stop: Event) -> None:
        with self._factory.begin() as session:
            store = WearableSyncRepository(session, self._owner)
            if not store.try_lock():
                return
            jobs = CompletionRepository(session, self._owner)
            now = self._clock()
            state = store.get(signal)
            demand = jobs.demand(signal, now)
            query = next_window(self._owner, signal, state, now, demand=demand)
            if query is None:
                return
            expedited = bool(state and now < state.last_attempt_at + INTERVAL)

            # Credential rotation commits independently even if a later page fails.
            # Never hold the consent row lock between requests or during backoff.
            with self._factory() as auth_session:
                grants = GoogleHealthRepository(auth_session, self._owner)
                grant = grants.pin_grant(signal)
                if grant is None:
                    return
                if demand and demand.grant_id != grant:
                    return

                def cancelled() -> bool:
                    if stop.is_set():
                        return True
                    if not expedited:
                        return False
                    # Do not hold a check-in lock over HTTP. Recheck deletion,
                    # expiry and consent between pages and retries instead.
                    active = jobs.demand(signal, self._clock())
                    return not active or not active.requested or active.grant_id != grant

                auth = GoogleHealthService(
                    grants,
                    self._provider,
                    self._encryption,
                    mode="google_health",
                    clock=self._clock,
                    expected_grant=grant,
                )
                reader = GoogleHealthReader(
                    auth,
                    transport=self._transport,
                    cancelled=cancelled,
                    clock=self._clock,
                    time_zone=self._time_zone,
                    sleep=stop.wait,
                )
                try:
                    readings = reader.read(query)
                except ReadFailure as exc:
                    # The provider's cooldown applies to the shared import even if the
                    # triggering check-in disappeared or shutdown interrupted a retry.
                    if not exc.retry_after and (exc.reason == "cancelled" or cancelled()):
                        return
                    if not GoogleHealthRepository(session, self._owner).still_granted(
                        grant, signal, self._clock()
                    ):
                        return
                    attempted = self._clock()
                    try:
                        retry = attempted + exc.retry_after if exc.retry_after else None
                    except OverflowError:
                        retry = datetime.max.replace(tzinfo=UTC)
                    store.fail(signal, exc.reason, attempted_at=attempted, retry_after=retry)
                    return

            if cancelled():
                return
            # Stage the page set, then verify consent under lock through commit.
            # Discard even a complete read if unlink or a new login won the race.
            received = self._clock()
            store.save(signal, readings, through=query.end, received_at=received)
            if cancelled() or not GoogleHealthRepository(session, self._owner).still_granted(
                grant, signal, self._clock()
            ):
                session.rollback()
                return
            jobs.import_succeeded(signal, grant, query, received)
