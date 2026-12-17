"""Exercise check-in-triggered imports using a private test DB and fake Google pages."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from unittest.mock import Mock, call
from uuid import uuid4

import httpx
import pytest
import sqlalchemy as sa
from app import worker
from app.db.models import MoodCompletion, MoodSnapshot, WearableRevision, WearableSyncState
from app.db.session import _session_factory
from app.repositories.completion_repository import CompletionRepository, SyncDemand
from app.repositories.diary_repository import DiaryRepository
from app.repositories.google_health_repository import GoogleHealthRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.diary import CheckIn, Correction
from app.schemas.predictors import VERSION
from app.services.diary_service import DiaryService, MissingEntry
from app.services.encryption_service import EncryptionService
from app.services.features.snapshot import predictors_for_entry
from app.services.google_health_provider import GoogleHealthProvider, ProviderError, TokenGrant
from app.services.google_health_service import GoogleHealthService
from app.services.snapshot_completion import finalize_due_once, refresh_previews_once
from app.services.wearable_sync import INTERVAL, WearableSync, next_window
from cryptography.fernet import Fernet

START = datetime(2026, 12, 15, 10, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)


def event(at=START):
    return CheckIn(
        client_event_id=uuid4(),
        questionnaire_version="v1",
        time_zone="UTC",
        observed_at=at,
        answered_at=at + MINUTE,
        source="personal",
        energy=5,
    )


def steps(at, value):
    return {
        "steps": {
            "interval": {"startTime": at.isoformat(), "endTime": (at + MINUTE).isoformat()},
            "count": str(value),
        }
    }


def minutes():
    return [steps(START + i * MINUTE, 0) for i in range(-30, 0)]


def test_acceleration_never_overrides_throttling_or_the_regular_success_cooldown():
    owner = uuid4()
    state = WearableSyncState(last_attempt_at=START, through=START, status="ok")
    pending = SyncDemand(uuid4(), START - timedelta(hours=10), True)
    assert next_window(owner, "steps", state, START + MINUTE / 2, demand=pending) is None
    query = next_window(owner, "steps", state, START + MINUTE, demand=pending)
    assert query.start == pending.earliest - 30 * MINUTE
    satisfied = pending._replace(requested=False)
    assert next_window(owner, "steps", state, START + MINUTE, demand=satisfied) is None
    assert (
        next_window(owner, "steps", state, START + INTERVAL, demand=satisfied).start == query.start
    )
    for status in ("error", "unsupported", "denied"):
        state.status = status
        assert next_window(owner, "steps", state, START + MINUTE, demand=pending) is None
    state.retry_after = START + 31 * MINUTE
    assert next_window(owner, "steps", state, START + INTERVAL, demand=pending) is None
    assert next_window(owner, "steps", state, state.retry_after, demand=pending)


def test_diary_loop_wakes_sync_only_for_new_previews(monkeypatch):
    owner, factory, sync = uuid4(), Mock(), Mock()
    monkeypatch.setenv("OWNER_USER_ID", str(owner))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    monkeypatch.setattr(worker, "WorkerHealthServer", Mock())
    monkeypatch.setattr(worker.signal, "signal", Mock())
    monkeypatch.setattr(worker, "process_pending_once", Mock(return_value=0))
    monkeypatch.setattr(worker, "finalize_due_once", Mock(return_value=0))
    monkeypatch.setattr(worker, "refresh_previews_once", Mock(side_effect=[0, 2]))

    def run(runtime):
        assert runtime.run_once() == 0
        sync.wake.assert_not_called()
        assert runtime.run_once() == 2
        sync.wake.assert_called_once_with()

    monkeypatch.setattr(worker.WorkerRuntime, "run_forever", run)
    worker.run_worker(session_factory=factory, diary_extractor=Mock(), sync=sync)


class Harness:
    def __init__(self):
        self.owner = uuid4()
        self.factory = _session_factory()
        self.now = START + 4 * MINUTE
        self.provider = Mock(spec=GoogleHealthProvider)
        self.provider.authorization_url.side_effect = lambda state, verifier: state
        self.provider.exchange.return_value = TokenGrant(
            "synthetic", "refresh", 86400 * 3, frozenset({"steps"})
        )
        self.encryption = EncryptionService(encryption_key=Fernet.generate_key().decode())
        self.handler = Mock(return_value=httpx.Response(200, json={}))
        self.worker = self.new_worker()

    def clock(self):
        return self.now

    def new_worker(self):
        return WearableSync(
            self.factory,
            self.owner,
            self.provider,
            self.encryption,
            time_zone="UTC",
            clock=self.clock,
            transport=httpx.MockTransport(self.handler),
        )

    def service(self, session, *, enabled=True):
        return DiaryService(
            DiaryRepository(session, self.owner, require_grant=True, sync_enabled=enabled),
            VERSION,
            clock=self.clock,
        )

    def submit(self, payload, **options):
        with self.factory() as session:
            return self.service(session, **options).submit(payload)

    def display(self, entry):
        with self.factory() as session:
            return self.service(session).readings(entry.id)

    def prepare(self):
        worker.process_pending_once(
            session_factory=self.factory,
            diary_extractor=worker.stored_window_extractor(self.factory, version=VERSION),
        )
        return refresh_previews_once(self.factory, self.owner, clock=self.clock)

    def run(self):
        self.worker._sync("steps", Event())

    def demand(self):
        with self.factory() as session:
            return CompletionRepository(session, self.owner).demand("steps", self.clock())

    def checkpoint(self):
        with self.factory() as session:
            return WearableSyncRepository(session, self.owner).get("steps")

    def stored_counts(self):
        # Every test has a fresh database, so stray writes to another key also fail.
        with self.factory() as session:
            return tuple(
                session.scalar(sa.select(sa.func.count()).select_from(model))
                for model in (MoodSnapshot, MoodCompletion, WearableRevision)
            )


@pytest.fixture
def live(migrated_diary_database, monkeypatch):
    def no_network(*args, **kwargs):
        pytest.fail("No real provider requests in a synthetic test")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    h = Harness()
    monkeypatch.setenv("OWNER_USER_ID", str(h.owner))
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", VERSION)
    with h.factory() as session:
        h.auth = GoogleHealthService(
            GoogleHealthRepository(session, h.owner),
            h.provider,
            h.encryption,
            mode="google_health",
            clock=h.clock,
        )
        assert h.auth.finish(h.auth.start(), "code", None) == "partial"
        with h.factory.begin() as save:
            WearableSyncRepository(save, h.owner).save(
                "steps", (), through=START - MINUTE, received_at=START - MINUTE
            )
        yield h


def test_two_check_ins_share_one_request_with_distinct_windows_and_immutable_inputs(live):
    h = live
    payload = event()
    first = h.submit(payload)
    second = h.submit(event(START + 2 * MINUTE))
    assert h.submit(payload).id == first.id
    assert h.display(first).watch_status["steps"].state == "waiting"
    assert h.prepare() == 2
    assert h.demand().requested
    assert h.display(first).watch_status["sleep"].state == "denied"
    with h.factory() as session:
        before = session.get(MoodSnapshot, (first.id, VERSION)).data
        assert predictors_for_entry(DiaryRepository(session, h.owner), first.id).empty

    h.handler.assert_not_called()
    h.handler.return_value = httpx.Response(
        200, json={"dataPoints": [*minutes(), steps(START + MINUTE, 9)]}
    )
    h.worker = h.new_worker()  # restart without the in-memory wake
    h.worker.run_once(Event())
    assert h.handler.call_count == 1
    assert h.prepare() == 2
    display = h.display(first)
    assert display.signals.steps.value == 0
    assert display.watch_status["steps"].state == "ready"
    assert display.watch_status["steps"].received_later
    assert h.display(second).signals.steps.value == 9
    with h.factory() as session:
        assert session.get(MoodSnapshot, (first.id, VERSION)).data == before
        assert predictors_for_entry(DiaryRepository(session, h.owner), first.id).empty
        diary = h.service(session)
        assert diary.snapshot(first.id).signals.steps.value is None
        assert diary.export_snapshots([first.id]).rows[0].completed.status == "pending"
        assert diary.latest_readings().entry_id == second.id
    with h.factory() as session:
        h.service(session).correct(first.id, Correction(expected_revision=1, energy=3))
    assert h.submit(payload).revision == 2
    h.now += 2 * MINUTE
    assert h.prepare() == 0
    h.run()
    assert h.handler.call_count == 1

    h.now = START + DAY
    assert finalize_due_once(h.factory, h.owner, clock=h.clock) == 1
    assert h.display(first).signals.steps.value == 0
    with h.factory() as session:
        job = CompletionRepository(session, h.owner).intent(first.id)
        assert job.preview is None and not job.preview_due and job.request_signals == []
        assert h.service(session).export_snapshots([first.id]).rows[0].real_time.predictors.empty


def test_first_attempt_empty_then_normal_sync_resolves_the_gap(live):
    h = live
    entry = h.submit(event())
    assert h.prepare() == 1
    h.run()
    assert h.prepare() == 1
    assert not h.demand().requested
    h.now += 2 * MINUTE
    h.run()
    assert h.handler.call_count == 1
    assert h.display(entry).watch_status["steps"].state == "waiting"
    h.now += INTERVAL
    h.handler.return_value = httpx.Response(200, json={"dataPoints": minutes()})
    h.run()
    assert h.prepare() == 1
    assert h.handler.call_count == 2
    assert h.display(entry).watch_status["steps"].received_later
    assert h.display(entry).signals.steps.value == 0


def test_usable_partial_window_keeps_its_offline_lookback_until_complete(live):
    h = live
    old = START - timedelta(hours=12)
    entry = h.submit(event(old))
    assert h.prepare() == 1
    buckets = [steps(old + i * MINUTE, 1) for i in range(-30, 0)]
    h.handler.return_value = httpx.Response(200, json={"dataPoints": buckets[6:]})
    h.run()
    assert h.prepare() == 1
    partial = h.display(entry)
    assert partial.signals.steps.value == 24
    assert partial.signals.steps.missing_reason is None
    assert partial.watch_status["steps"].state == "waiting"
    assert h.demand().earliest == old and not h.demand().requested

    h.now += INTERVAL
    h.handler.return_value = httpx.Response(200, json={"dataPoints": buckets})
    h.run()
    assert h.prepare() == 1
    assert h.display(entry).signals.steps.value == 30
    assert h.display(entry).watch_status["steps"].state == "ready"
    assert not h.demand()

    # A new check-in with a complete window can reuse those same stored records.
    other = h.submit(event(old))
    assert h.prepare() == 1
    assert h.display(other).watch_status["steps"].state == "ready"
    h.now += 2 * MINUTE
    h.run()
    assert h.handler.call_count == 2


def test_scheduled_page_in_flight_reuses_the_request_without_blocking_the_save(live):
    h = live
    h.now += INTERVAL
    saved = []

    def while_reading(request):
        # The provider holds its auth row until this page returns. A diary save
        # must still commit, even with the importer paused in the same process.
        with h.factory() as session:
            sa.event.listen(
                session,
                "after_begin",
                lambda s, t, conn: conn.execute(sa.text("SET LOCAL lock_timeout = '2s'")),
            )
            saved.append(h.service(session).submit(event()))
        return httpx.Response(200, json={"dataPoints": minutes()})

    h.handler.side_effect = while_reading
    h.run()
    assert h.prepare() == 1
    assert h.display(saved[0]).signals.steps.value == 0
    h.now += 2 * MINUTE
    h.run()
    assert h.handler.call_count == 1


def test_failure_retry_after_survives_restart_and_deadline_is_terminal(live):
    h = live
    entry = h.submit(event())
    h.prepare()
    h.handler.return_value = httpx.Response(429, headers={"Retry-After": "1800"})
    h.run()
    assert h.display(entry).watch_status["steps"].state == "temporary_error"
    h.worker = h.new_worker()
    h.now += INTERVAL
    h.run()
    assert h.handler.call_count == 1
    h.now += INTERVAL
    h.handler.return_value = httpx.Response(200, json={})
    h.run()
    assert h.handler.call_count == 2
    h.now = START + DAY
    assert h.display(entry).watch_status["steps"].state == "expired"
    assert finalize_due_once(h.factory, h.owner, clock=h.clock) == 1
    assert h.display(entry).watch_status["steps"].state == "expired"
    assert not h.demand()


@pytest.mark.parametrize("change", ["delete", "revoke", "replace", "disabled", "expired"])
def test_cancelled_or_ineligible_entry_never_expedites_a_read(live, change):
    h = live
    observed = START - DAY if change == "expired" else START
    entry = h.submit(event(observed), enabled=change != "disabled")
    h.prepare()
    if change == "delete":
        with h.factory() as session:
            h.service(session).delete(entry.id)
        with pytest.raises(MissingEntry):
            h.display(entry)
    elif change in ("revoke", "replace"):
        h.auth.unlink()
        if change == "replace":
            h.auth.finish(h.auth.start(), "different", None)
        assert h.display(entry).watch_status["steps"].state in ("denied", "disconnected")
    else:
        assert h.display(entry).watch_status["steps"].state == change
    assert not h.demand()
    h.run()
    h.handler.assert_not_called()


def test_offline_upload_covers_original_window_and_cancels_if_deleted_during_read(live):
    h = live
    old = START - timedelta(hours=12)
    entry = h.submit(event(old))
    h.prepare()
    captured = []

    def delete(request):
        captured.append(request.url.params["filter"])
        with h.factory() as session:
            h.service(session).delete(entry.id)
        return httpx.Response(
            200, json={"dataPoints": [steps(old - MINUTE, 4)], "nextPageToken": "p"}
        )

    h.handler.side_effect = delete
    h.run()
    assert "2026-12-14T21:30:00Z" in captured[0]
    assert h.handler.call_count == 1 and not h.demand()
    with h.factory() as session:
        state = WearableSyncRepository(session, h.owner).get("steps")
        assert state.through == START - MINUTE
        assert not CompletionRepository(session, h.owner).intent(entry.id)


@pytest.mark.parametrize("failure", ["timeout", "throttle"])
def test_restart_retries_the_whole_window_once_and_preserves_eligibility(live, failure):
    h = live
    payload = event()
    entry = h.submit(payload)
    assert h.prepare() == 1
    with h.factory() as session:
        original = session.get(MoodSnapshot, (entry.id, VERSION))
        assert original.fulfilled_at is not None
        assert predictors_for_entry(DiaryRepository(session, h.owner), entry.id).empty

    # Drop page two. The first page is never a successful import on its own.
    first = httpx.Response(200, json={"dataPoints": minutes()[:12], "nextPageToken": "more"})
    if failure == "timeout":
        failed = [httpx.ReadTimeout("synthetic") for _ in range(3)]
        delay = INTERVAL
    else:
        failed = [httpx.Response(429, headers={"Retry-After": "1800"})]
        delay = 30 * MINUTE
    h.handler.side_effect = [first, *failed]
    stop = Mock(spec=Event)
    stop.is_set.return_value = False
    stop.wait.return_value = False
    h.worker.run_once(stop)
    assert stop.wait.call_args_list == ([call(0.25), call(0.5)] if failure == "timeout" else [])
    assert h.handler.call_count == 1 + len(failed)
    assert h.stored_counts() == (1, 1, 0)
    state = h.checkpoint()
    assert state.status == "error" and state.through == state.last_success_at == START - MINUTE
    assert h.demand().requested
    assert h.display(entry).watch_status["steps"].state == "temporary_error"

    # Reconstruct the worker. Neither waking it nor uploading a duplicate can
    # bypass a committed delay, even a microsecond before the next attempt.
    retry_at = h.now + delay
    h.now = retry_at - timedelta(microseconds=1)
    h.worker = h.new_worker()
    assert h.submit(payload).id == entry.id
    h.handler.reset_mock(side_effect=True)
    h.handler.return_value = httpx.Response(200, json={"dataPoints": minutes()})
    h.worker.run_once(Event())
    h.handler.assert_not_called()
    h.now = retry_at
    h.worker.run_once(Event())
    h.handler.assert_called_once()
    assert "pageToken" not in h.handler.call_args.args[0].url.params
    assert h.prepare() == 1
    assert h.display(entry).watch_status["steps"].received_later
    assert h.checkpoint().retry_after is None
    assert not h.demand()

    # A second successful poll of the same readings preserves first receipt.
    h.now += INTERVAL
    h.new_worker().run_once(Event())
    assert h.handler.call_count == 2
    h.prepare()
    assert h.display(entry).signals.steps.available_at == retry_at
    h.now = START + DAY
    assert finalize_due_once(h.factory, h.owner, clock=h.clock) == 1
    assert finalize_due_once(h.factory, h.owner, clock=h.clock) == 0
    assert h.stored_counts() == (1, 1, 30)
    with h.factory() as session:
        frozen = session.get(MoodSnapshot, (entry.id, VERSION))
        assert (frozen.fulfilled_at, frozen.data) == (original.fulfilled_at, original.data)
        pair = h.service(session).export_snapshots([entry.id]).rows[0]
        assert pair.real_time.predictors.empty
        assert pair.completed.predictors.steps_per_observed_minute == 0


@pytest.mark.parametrize("action", ["shutdown", "delete"])
@pytest.mark.parametrize("throttled", [False, True])
def test_cancellation_during_slow_fetch_discards_data_but_honors_provider_limits(
    live, action, throttled
):
    h = live
    entry = h.submit(event())
    assert h.prepare() == 1
    started, release, stop = Event(), Event(), Event()

    def slow_page(request):
        started.set()
        if not release.wait(15):
            pytest.fail("The check-in operation waited for the provider")
        if throttled:
            return httpx.Response(429, headers={"Retry-After": "1800"})
        return httpx.Response(200, json={"dataPoints": minutes(), "nextPageToken": "unused"})

    h.handler.side_effect = slow_page
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(h.worker.run_once, stop)
        try:
            assert started.wait(10)
            if action == "delete":
                with h.factory() as session:
                    h.service(session).delete(entry.id)
            else:
                stop.set()
        finally:
            release.set()
        pending.result(timeout=10)

    h.handler.assert_called_once()
    state = h.checkpoint()
    assert state.through == state.last_success_at == START - MINUTE
    assert state.retry_after == (h.now + 30 * MINUTE if throttled else None)
    remaining = 0 if action == "delete" else 1
    assert h.stored_counts() == (remaining, remaining, 0)
    if action == "delete":
        with pytest.raises(MissingEntry):
            h.display(entry)

    # Scheduled sync can resume regardless of whether the original job survived.
    h.handler.side_effect = None
    h.handler.return_value = httpx.Response(200, json={"dataPoints": minutes()})
    h.worker = h.new_worker()
    if throttled:
        h.now += INTERVAL
        h.worker.run_once(Event())
        h.handler.assert_called_once()
    h.now += INTERVAL
    h.worker.run_once(Event())
    assert h.handler.call_count == 2
    assert h.prepare() == remaining
    assert h.stored_counts() == (remaining, remaining, 30)
    if action == "shutdown":
        assert h.display(entry).watch_status["steps"].state == "ready"


def test_permanent_auth_loss_stops_requests_across_restart_and_keeps_diary(live):
    h = live
    entry = h.submit(event())
    assert h.prepare() == 1
    h.handler.return_value = httpx.Response(401)
    h.provider.refresh.side_effect = ProviderError(permanent=True)
    h.worker.run_once(Event())
    assert h.display(entry).watch_status["steps"].state == "reconnect_required"
    assert not h.demand()
    h.now += INTERVAL
    with h.factory() as session:
        h.service(session).correct(entry.id, Correction(expected_revision=1, energy=3))
    other = h.submit(event(h.now - MINUTE))
    h.prepare()
    h.new_worker().run_once(Event())
    h.handler.assert_called_once()
    h.provider.refresh.assert_called_once()
    assert h.checkpoint().through == START - MINUTE
    assert h.stored_counts() == (2, 2, 0)
    assert h.display(other).watch_status["steps"].state == "reconnect_required"
    h.now = START + DAY
    assert finalize_due_once(h.factory, h.owner, clock=h.clock) == 1
    with h.factory() as session:
        pair = h.service(session).export_snapshots([entry.id]).rows[0]
        assert pair.revision == 2 and pair.completed.finalized_at == h.now
        assert pair.completed.status == "missing" and pair.completed.predictors.empty
