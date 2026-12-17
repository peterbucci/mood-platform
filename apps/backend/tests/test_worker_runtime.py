from __future__ import annotations

from threading import Event
from unittest.mock import Mock

import pytest
from app import worker
from app.services.worker_runtime import WorkerRuntime


def test_runtime_stops_when_shutdown_requested() -> None:
    call_count = 0

    def run_once() -> int:
        nonlocal call_count
        call_count += 1
        runtime.request_shutdown()
        return 1

    runtime = WorkerRuntime(run_once_fn=run_once, base_idle_sleep_seconds=0.01)
    runtime.run_forever()

    assert call_count == 1
    assert runtime.shutdown_requested is True
    assert runtime.in_flight is False
    assert runtime.last_loop_at is not None


def test_runtime_idles_when_no_work() -> None:
    call_count = 0
    sleep_calls: list[float] = []

    def run_once() -> int:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            runtime.request_shutdown()
        return 0

    runtime = WorkerRuntime(
        run_once_fn=run_once,
        base_idle_sleep_seconds=0.25,
        max_idle_sleep_seconds=1.0,
        sleep_fn=lambda seconds: sleep_calls.append(seconds),
    )
    runtime.run_forever()

    assert call_count == 2
    assert sleep_calls == [0.25]


def test_runtime_applies_exponential_idle_backoff() -> None:
    call_count = 0
    sleep_calls: list[float] = []

    def run_once() -> int:
        nonlocal call_count
        call_count += 1
        if call_count == 4:
            runtime.request_shutdown()
        return 0

    runtime = WorkerRuntime(
        run_once_fn=run_once,
        base_idle_sleep_seconds=0.5,
        max_idle_sleep_seconds=2.0,
        backoff_multiplier=2.0,
        sleep_fn=lambda seconds: sleep_calls.append(seconds),
    )
    runtime.run_forever()

    assert call_count == 4
    assert sleep_calls == [0.5, 1.0, 2.0]


@pytest.mark.parametrize("signum", [worker.signal.SIGTERM, worker.signal.SIGINT])
def test_shutdown_interrupts_idle_wait_and_drains_sync_before_health_stop(monkeypatch, signum):
    handlers = {}
    stop, polling, wake = Event(), Event(), Event()
    order = []
    sync, health = Mock(), Mock()

    def wait_for_shutdown(shutdown: Event) -> None:
        polling.set()
        if wake.wait(timeout=5) and shutdown.is_set():
            order.append("sync stopped")

    def interrupt_idle(seconds: float) -> bool:
        assert seconds == 0.1
        assert polling.wait(timeout=5)
        # Invoke the installed handler without sending a process signal to pytest.
        handlers[signum](signum, None)
        assert stop.is_set()
        return True

    sync.run_forever.side_effect = wait_for_shutdown
    sync.wake.side_effect = wake.set
    health.stop.side_effect = lambda: order.append("health stopped")
    monkeypatch.setattr(worker.signal, "signal", handlers.__setitem__)
    monkeypatch.setattr(worker, "WorkerHealthServer", lambda **kwargs: health)
    monkeypatch.setattr(worker, "Event", lambda: stop)
    monkeypatch.setattr(stop, "wait", interrupt_idle)
    # A second pass would mean the idle wait ignored the shutdown.
    monkeypatch.setattr(worker, "process_pending_once", Mock(side_effect=[0, AssertionError()]))

    worker.run_worker(session_factory=Mock(), sync=sync, base_idle_sleep_seconds=0.1)

    sync.run_forever.assert_called_once_with(stop)
    assert order == ["sync stopped", "health stopped"]
