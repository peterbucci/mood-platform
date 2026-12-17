"""Worker startup with an isolated environment and no database, listener or live provider."""

import os
import traceback
from unittest.mock import Mock, patch

import pytest
from app import worker


@pytest.fixture(autouse=True)
def isolated_worker(monkeypatch):
    monkeypatch.setattr(worker.logging, "basicConfig", Mock())
    monkeypatch.setattr(worker, "build_session_factory", Mock())
    monkeypatch.setattr(worker, "run_worker", Mock())
    with patch.dict(os.environ, {"DATABASE_URL": "postgresql://localhost/mood_test"}, clear=True):
        yield


@pytest.mark.parametrize(
    "name, value",
    [
        ("WORKER_BASE_IDLE_SLEEP_SECONDS", "synthetic-private"),
        ("WORKER_BASE_IDLE_SLEEP_SECONDS", " "),
        ("WORKER_BASE_IDLE_SLEEP_SECONDS", "0.09"),
        ("WORKER_BASE_IDLE_SLEEP_SECONDS", "NaN"),
        ("WORKER_MAX_IDLE_SLEEP_SECONDS", "301"),
        ("WORKER_MAX_IDLE_SLEEP_SECONDS", "inf"),
        ("WORKER_MAX_IDLE_SLEEP_SECONDS", "0.5"),  # Below the default base interval.
        ("WORKER_BACKOFF_MULTIPLIER", "0.99"),
        ("WORKER_BACKOFF_MULTIPLIER", "10.1"),
        ("WORKER_BACKOFF_MULTIPLIER", "-inf"),
        ("WORKER_REQUEST_BATCH_SIZE", "0"),
        ("WORKER_REQUEST_BATCH_SIZE", "1001"),
        ("WORKER_REQUEST_BATCH_SIZE", "1.5"),
        ("WORKER_HEALTH_PORT", "synthetic-private"),
        ("WORKER_HEALTH_PORT", "0"),
        ("WORKER_HEALTH_PORT", "65536"),
        ("WORKER_HEALTH_HOST", "http://synthetic-private"),
        ("WORKER_HEALTH_HOST", "invalid..host"),
        ("LOG_LEVEL", "synthetic-private"),
    ],
)
def test_bad_override_stops_before_worker_start(name, value, caplog):
    os.environ[name] = value
    with pytest.raises(RuntimeError, match=name) as error:
        worker.main()
    assert "synthetic-private" not in "".join(traceback.format_exception(error.value)) + caplog.text
    worker.logging.basicConfig.assert_not_called()
    worker.build_session_factory.assert_not_called()
    worker.run_worker.assert_not_called()


def test_missing_overrides_keep_defaults():
    assert worker.main() == 0
    worker.run_worker.assert_called_once_with(
        session_factory=worker.build_session_factory.return_value,
        diary_extractor=None,
        sync=None,
        base_idle_sleep_seconds=1.0,
        max_idle_sleep_seconds=5.0,
        backoff_multiplier=2.0,
        request_batch_size=100,
        health_host="0.0.0.0",
        health_port=3001,
    )


def test_valid_overrides_reach_the_loop():
    os.environ.update(
        WORKER_BASE_IDLE_SLEEP_SECONDS="0.1",
        WORKER_MAX_IDLE_SLEEP_SECONDS="300",
        WORKER_BACKOFF_MULTIPLIER="1",
        WORKER_REQUEST_BATCH_SIZE="1000",
        WORKER_HEALTH_HOST="127.0.0.1",
        WORKER_HEALTH_PORT="65535",
        LOG_LEVEL="warning",
    )
    assert worker.main() == 0
    assert worker.logging.basicConfig.call_args.kwargs["level"] == "WARNING"
    worker.run_worker.assert_called_once_with(
        session_factory=worker.build_session_factory.return_value,
        diary_extractor=None,
        sync=None,
        base_idle_sleep_seconds=0.1,
        max_idle_sleep_seconds=300.0,
        backoff_multiplier=1.0,
        request_batch_size=1000,
        health_host="127.0.0.1",
        health_port=65535,
    )
