"""Scheduled, consent-scoped sync. Each signal commits independently of diary jobs."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import UUID

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import WearableSyncState
from app.repositories.google_health_repository import GoogleHealthRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.wearable import Signal, WearableQuery
from app.services.encryption_service import EncryptionService
from app.services.google_health_provider import GoogleHealthProvider
from app.services.google_health_readings import GoogleHealthReader, ReadFailure
from app.services.google_health_service import SIGNALS, GoogleHealthService

logger = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=15)
DAY = timedelta(days=1)


def next_window(
    owner: UUID, signal: Signal, state: WearableSyncState | None, now: datetime
) -> WearableQuery | None:
    if state and now < state.last_attempt_at + INTERVAL:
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

    def run_forever(self, stop: Event) -> None:
        while not stop.is_set():
            self.run_once(stop)
            stop.wait(60)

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
            query = next_window(self._owner, signal, store.get(signal), self._clock())
            if query is None:
                return

            # Credential rotation commits independently even if a later page fails.
            # Never hold the consent row lock between requests or during backoff.
            with self._factory() as auth_session:
                grants = GoogleHealthRepository(auth_session, self._owner)
                grant = grants.pin_grant(signal)
                if grant is None:
                    return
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
                    cancelled=stop.is_set,
                    time_zone=self._time_zone,
                    sleep=stop.wait,
                )
                try:
                    readings = reader.read(query)
                except ReadFailure as exc:
                    if exc.reason != "cancelled" and not stop.is_set():
                        if GoogleHealthRepository(session, self._owner).still_granted(
                            grant, signal, self._clock()
                        ):
                            store.fail(signal, exc.reason, attempted_at=self._clock())
                    return

            if stop.is_set():
                return
            # Stage the page set, then verify consent under lock through commit.
            # Discard even a complete read if unlink or a new login won the race.
            store.save(signal, readings, through=query.end, received_at=self._clock())
            if stop.is_set() or not GoogleHealthRepository(session, self._owner).still_granted(
                grant, signal, self._clock()
            ):
                session.rollback()
