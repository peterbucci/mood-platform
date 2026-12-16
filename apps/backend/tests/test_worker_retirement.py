"""The production worker cannot activate a historical Fitbit job or use live secrets."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import httpx
import pytest
from app import worker
from app.services.fitbit_data_client import build_fitbit_client
from app.settings import ProviderConfigurationError


@pytest.fixture(autouse=True)
def offline_worker(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/worker_test")
    monkeypatch.delenv("WEARABLE_MODE", raising=False)


@pytest.fixture
def two_iterations(monkeypatch):
    def forbid_network(*args, **kwargs):
        pytest.fail("Worker tried to make an outbound request")

    def run_twice(runtime):
        assert runtime.run_once() == 0
        assert runtime.run_once() == 0

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbid_network)
    monkeypatch.setattr(worker, "WorkerHealthServer", Mock())
    monkeypatch.setattr(worker.signal, "signal", Mock())
    monkeypatch.setattr(worker.WorkerRuntime, "run_forever", run_twice)


@pytest.mark.parametrize("mode", ["disconnected", "legacy", "static"])
def test_startup_never_dispatches_legacy_jobs(monkeypatch, mode, two_iterations):
    monkeypatch.delenv("FITBIT_CLIENT_ID", raising=False)
    monkeypatch.delenv("FITBIT_STATIC_PAYLOAD", raising=False)
    if mode == "legacy":
        monkeypatch.setenv("FITBIT_CLIENT_ID", "old-client")
    if mode == "static":
        monkeypatch.setenv("FITBIT_STATIC_PAYLOAD", '{"steps": 42}')
    factory = Mock()
    monkeypatch.setattr(worker, "build_session_factory", lambda: factory)
    assert worker.main() == 0
    factory.assert_not_called()


@pytest.mark.parametrize("version", ["diary-window-v1", "diary-window-v2", "diary-window-v3"])
def test_version_opt_in_installs_only_the_stored_reader(monkeypatch, version):
    monkeypatch.setenv("FEATURE_EXTRACTOR_VERSION", version)
    monkeypatch.setenv("FITBIT_STATIC_PAYLOAD", '{"steps": 42}')
    factory, extractor, start = Mock(), Mock(), Mock()
    monkeypatch.setattr(worker, "build_session_factory", lambda: factory)
    monkeypatch.setattr(worker, "stored_window_extractor", extractor)
    monkeypatch.setattr(worker, "run_worker", start)
    assert worker.main() == 0
    extractor.assert_called_once_with(factory, version=version)
    assert start.call_args.kwargs["diary_extractor"] is extractor.return_value


def test_fixture_factory_cannot_fall_back_to_live_access(monkeypatch):
    monkeypatch.delenv("FITBIT_STATIC_PAYLOAD", raising=False)
    monkeypatch.setenv("FITBIT_CLIENT_ID", "old-client")
    with pytest.raises(ProviderConfigurationError, match="retired"):
        build_fitbit_client(session_factory=Mock())


def test_provider_configuration_error_pauses_all_jobs(monkeypatch, two_iterations, caplog):
    repo = Mock()
    repo.pending.return_value = [
        (uuid4(), datetime.now(UTC), False),
        (uuid4(), datetime.now(UTC), False),
    ]
    monkeypatch.setattr(worker, "DiaryRepository", Mock(return_value=repo))
    extract = Mock(side_effect=ProviderConfigurationError("synthetic-secret"))
    worker.run_worker(session_factory=MagicMock(), diary_extractor=extract)
    extract.assert_called_once()
    repo.pending.assert_called_once()
    repo.fulfill.assert_not_called()
    assert "synthetic-secret" not in caplog.text
    assert "extraction paused" in caplog.text


@pytest.mark.parametrize(
    "data",
    [{}, {"steps": None, "sleep": None}, {"steps": {"__missing": True, "reason": "denied"}}],
)
def test_no_measurements_are_explicitly_ineligible(monkeypatch, data):
    repo = Mock()
    entry = uuid4()
    repo.pending.return_value = [(entry, datetime.now(UTC), False)]
    monkeypatch.setattr(worker, "DiaryRepository", Mock(return_value=repo))
    assert (
        worker.process_pending_once(session_factory=MagicMock(), diary_extractor=lambda *_: data)
        == 1
    )
    saved = repo.fulfill.call_args.args[2]
    assert saved == {**data, "analysis_eligible": False, "missing_reason": "no_measurements"}


def test_temporary_failure_does_not_drop_later_zero_reading(monkeypatch):
    repo = Mock()
    first, second = uuid4(), uuid4()
    repo.pending.return_value = [
        (first, datetime.now(UTC), False),
        (second, datetime.now(UTC), False),
    ]
    monkeypatch.setattr(worker, "DiaryRepository", Mock(return_value=repo))
    extract = Mock(side_effect=[TimeoutError(), {"steps": 0}])
    assert worker.process_pending_once(session_factory=MagicMock(), diary_extractor=extract) == 1
    repo.fulfill.assert_called_once_with(
        second, worker.get_settings().FEATURE_EXTRACTOR_VERSION, {"steps": 0}
    )
