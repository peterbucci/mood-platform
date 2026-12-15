from __future__ import annotations

import json
import logging
import os
import signal
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_database_url_from_env
from app.repositories.diary_repository import DiaryRepository
from app.repositories.wearable_repository import WearableRepository
from app.schemas.predictors import VERSION, PredictorSnapshot
from app.services.features.snapshot import SUPPORTED_VERSIONS, build_snapshot
from app.services.mood_entry_service import get_owner_user_id
from app.services.worker_runtime import WorkerRuntime
from app.settings import ProviderConfigurationError, get_settings

logger = logging.getLogger(__name__)

DEFAULT_WORKER_BASE_IDLE_SLEEP_SECONDS = 1.0
DEFAULT_WORKER_MAX_IDLE_SLEEP_SECONDS = 5.0
DEFAULT_WORKER_BACKOFF_MULTIPLIER = 2.0
DEFAULT_WORKER_REQUEST_BATCH_SIZE = 100
DEFAULT_WORKER_HEALTH_HOST = "0.0.0.0"
DEFAULT_WORKER_HEALTH_PORT = 3001


class WorkerHealthServer:
    def __init__(
        self,
        *,
        runtime: WorkerRuntime,
        host: str = DEFAULT_WORKER_HEALTH_HOST,
        port: int = DEFAULT_WORKER_HEALTH_PORT,
    ) -> None:
        self._runtime = runtime
        self._host = host
        self._port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: Thread | None = None

    @property
    def bound_port(self) -> int:
        if self._server is None:
            return self._port
        return int(self._server.server_address[1])

    def start(self) -> None:
        runtime = self._runtime

        class _HealthHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path != "/healthz":
                    self.send_response(404)
                    self.end_headers()
                    return

                last_loop_at = runtime.last_loop_at
                payload = {
                    "status": "shutting_down" if runtime.shutdown_requested else "ok",
                    "shutting_down": runtime.shutdown_requested,
                    "in_flight": runtime.in_flight,
                    "last_loop_at": (
                        last_loop_at.astimezone(UTC).isoformat()
                        if last_loop_at is not None
                        else None
                    ),
                }
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _format: str, *_args: Any) -> None:
                return

        self._server = ThreadingHTTPServer((self._host, self._port), _HealthHandler)
        self._thread = Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        logger.info("Worker health server started on %s:%s", self._host, self.bound_port)

    def stop(self) -> None:
        if self._server is None:
            return

        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        logger.info("Worker health server stopped.")
        self._server = None
        self._thread = None


def build_session_factory() -> sessionmaker[Session]:
    engine = create_engine(get_database_url_from_env(), pool_pre_ping=True, hide_parameters=True)
    return sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


# A diary extractor gets the owner and cutoff only. It must read stored, eligible
# measurements. Never call the legacy request-time Fitbit fetcher for diary jobs.
DiaryExtractor = Callable[[uuid.UUID, datetime], dict[str, object]]


def stored_window_extractor(
    session_factory: sessionmaker[Session], *, version: str
) -> DiaryExtractor:
    def extract(owner: uuid.UUID, cutoff: datetime) -> dict[str, object]:
        with session_factory() as session:
            return build_snapshot(
                WearableRepository(session, owner),
                subject_id=str(owner),
                observed_at=cutoff,
                version=version,
            )

    return extract


def process_pending_once(
    *,
    session_factory: sessionmaker[Session],
    diary_extractor: DiaryExtractor | None = None,
    request_batch_size: int = DEFAULT_WORKER_REQUEST_BATCH_SIZE,
) -> int:
    # Leave historical requests untouched. With no stored-reading extractor,
    # wait without scanning the database or manufacturing sensor data.
    if diary_extractor is None:
        return 0
    owner = get_owner_user_id()
    version = get_settings().FEATURE_EXTRACTOR_VERSION
    with session_factory() as session:
        pending = DiaryRepository(session, owner).pending(version, request_batch_size)
    completed = 0
    for entry_id, cutoff, retrospective in pending:
        # Release the queue transaction before extraction. A competing worker
        # or deletion may win before the conditional update.
        try:
            snapshot = diary_extractor(owner, cutoff.astimezone(UTC))
            # Earlier injected extractors lack per-signal support. Preserve measured zeros.
            if version != VERSION and not any(
                value is not None and not (isinstance(value, dict) and value.get("__missing"))
                for value in snapshot.values()
            ):
                snapshot = {
                    **snapshot,
                    "analysis_eligible": False,
                    "missing_reason": "no_measurements",
                }
            if retrospective:
                # Preserve measurements for display, but never predict a recalled answer.
                snapshot = {
                    **snapshot,
                    "predictors": {},
                    "analysis_eligible": False,
                    "ineligibility_reason": "retrospective",
                }
            if version == VERSION:
                # Bind the result to the queued observation, including injected extractors.
                checked = PredictorSnapshot.model_validate(snapshot)
                checked.check_observation(cutoff, retrospective)
                snapshot = checked.model_dump(mode="json", exclude_unset=True)
        except ProviderConfigurationError:
            # A provider-wide failure cannot be fixed by trying another event.
            raise
        except Exception:
            # Keep this job pending. Do not log payloads or delay other entries.
            logger.warning("Diary snapshot unavailable. Retrying on a later iteration.")
            continue
        with session_factory.begin() as session:
            if DiaryRepository(session, owner).fulfill(entry_id, version, snapshot):
                completed += 1
    return completed


def run_worker(
    *,
    session_factory: sessionmaker[Session],
    base_idle_sleep_seconds: float = DEFAULT_WORKER_BASE_IDLE_SLEEP_SECONDS,
    max_idle_sleep_seconds: float = DEFAULT_WORKER_MAX_IDLE_SLEEP_SECONDS,
    backoff_multiplier: float = DEFAULT_WORKER_BACKOFF_MULTIPLIER,
    request_batch_size: int = DEFAULT_WORKER_REQUEST_BATCH_SIZE,
    health_host: str = DEFAULT_WORKER_HEALTH_HOST,
    health_port: int = DEFAULT_WORKER_HEALTH_PORT,
    diary_extractor: DiaryExtractor | None = None,
) -> None:
    def run_once() -> int:
        nonlocal diary_extractor
        try:
            return process_pending_once(
                session_factory=session_factory,
                request_batch_size=request_batch_size,
                diary_extractor=diary_extractor,
            )
        except ProviderConfigurationError:
            # Pause until reconfigured and restarted. Keep the diary and
            # worker health endpoint available, and never log provider details.
            logger.error("Wearable extraction paused. Check provider configuration and restart.")
            diary_extractor = None
            return 0

    runtime = WorkerRuntime(
        run_once_fn=run_once,
        base_idle_sleep_seconds=base_idle_sleep_seconds,
        max_idle_sleep_seconds=max_idle_sleep_seconds,
        backoff_multiplier=backoff_multiplier,
    )
    health_server = WorkerHealthServer(
        runtime=runtime,
        host=health_host,
        port=health_port,
    )

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s. Worker will shut down after in-flight iteration.", signum)
        runtime.request_shutdown()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("Starting diary worker loop.")
    health_server.start()
    try:
        runtime.run_forever()
        logger.info("Diary worker exited cleanly.")
    finally:
        health_server.stop()


def _parse_env_float(name: str, default: float) -> float:
    raw_value = os.getenv(name, "").strip()
    if not raw_value:
        return default
    try:
        return float(raw_value)
    except ValueError:
        logger.warning("Invalid %s value '%s'; using default %s.", name, raw_value, default)
        return default


def _parse_env_int(name: str, default: int) -> int:
    raw_value = os.getenv(name, "").strip()
    if not raw_value:
        return default
    try:
        return int(raw_value)
    except ValueError:
        logger.warning("Invalid %s value '%s'; using default %s.", name, raw_value, default)
        return default


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    session_factory = build_session_factory()
    version = get_settings().FEATURE_EXTRACTOR_VERSION
    run_worker(
        session_factory=session_factory,
        diary_extractor=(
            stored_window_extractor(session_factory, version=version)
            if version in SUPPORTED_VERSIONS
            else None
        ),
        base_idle_sleep_seconds=_parse_env_float(
            name="WORKER_BASE_IDLE_SLEEP_SECONDS",
            default=DEFAULT_WORKER_BASE_IDLE_SLEEP_SECONDS,
        ),
        max_idle_sleep_seconds=_parse_env_float(
            name="WORKER_MAX_IDLE_SLEEP_SECONDS",
            default=DEFAULT_WORKER_MAX_IDLE_SLEEP_SECONDS,
        ),
        backoff_multiplier=_parse_env_float(
            name="WORKER_BACKOFF_MULTIPLIER",
            default=DEFAULT_WORKER_BACKOFF_MULTIPLIER,
        ),
        request_batch_size=_parse_env_int(
            name="WORKER_REQUEST_BATCH_SIZE",
            default=DEFAULT_WORKER_REQUEST_BATCH_SIZE,
        ),
        health_host=os.getenv("WORKER_HEALTH_HOST", DEFAULT_WORKER_HEALTH_HOST),
        health_port=_parse_env_int(
            name="WORKER_HEALTH_PORT",
            default=DEFAULT_WORKER_HEALTH_PORT,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
