from __future__ import annotations

import json
import logging
import os
import re
import signal
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from typing import Any, TypeVar

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_database_url_from_env
from app.repositories.completion_repository import CompletionRepository
from app.repositories.diary_repository import DiaryRepository
from app.repositories.wearable_repository import WearableRepository
from app.repositories.wearable_sync_repository import WearableSyncRepository
from app.schemas.predictors import VERSION, PredictorSnapshot
from app.services.encryption_service import build_encryption_service
from app.services.features.snapshot import SUPPORTED_VERSIONS, build_snapshot
from app.services.google_health_provider import GoogleHealthProvider
from app.services.mood_entry_service import get_owner_user_id
from app.services.snapshot_completion import finalize_due_once, refresh_previews_once
from app.services.wearable_sync import WearableSync
from app.services.worker_runtime import WorkerRuntime
from app.settings import ProviderConfigurationError, get_settings
from app.startup import validate_startup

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
        logger.info("Worker health server started.")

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


class StoredWindowExtractor:
    def __init__(self, factory: sessionmaker[Session], version: str) -> None:
        self.factory = factory
        self.version = version

    def __call__(self, owner: uuid.UUID, cutoff: datetime) -> dict[str, object]:
        with self.factory() as session:
            return self.extract(session, owner, cutoff)

    def extract(
        self,
        session: Session,
        owner: uuid.UUID,
        cutoff: datetime,
        entry_id: uuid.UUID | None = None,
    ) -> dict[str, object]:
        if self.version != VERSION:
            return build_snapshot(
                WearableRepository(session, owner),
                subject_id=str(owner),
                observed_at=cutoff,
                version=self.version,
            )
        repo = CompletionRepository(session, owner)
        intent = repo.intent(entry_id) if entry_id else None
        google, allowed = repo.access(
            intent,
            datetime.now(UTC),
            live_without_intent=os.getenv("WEARABLE_MODE", "diary").strip() == "google_health",
        )
        return build_snapshot(
            WearableRepository(session, owner, google_only=google),
            subject_id=str(owner),
            observed_at=cutoff,
            allowed_signals=allowed,
        )


def stored_window_extractor(
    session_factory: sessionmaker[Session], *, version: str
) -> DiaryExtractor:
    return StoredWindowExtractor(session_factory, version)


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
            with session_factory.begin() as session:
                observed_at = cutoff.astimezone(UTC)
                if isinstance(diary_extractor, StoredWindowExtractor):
                    # A staged import may already have a pre-cutoff receipt time.
                    # Wait for its commit or rollback before freezing the original.
                    if version == VERSION and not WearableSyncRepository(session, owner).try_lock():
                        break
                    # The scope check and conditional write share a transaction.
                    # Only the reader, owner and time reach the feature functions.
                    snapshot = diary_extractor.extract(session, owner, observed_at, entry_id)
                else:
                    snapshot = diary_extractor(owner, observed_at)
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
                saved = DiaryRepository(session, owner).fulfill(entry_id, version, snapshot)
            if saved:
                completed += 1
        except ProviderConfigurationError:
            # A provider-wide failure cannot be fixed by trying another event.
            raise
        except Exception:
            # Keep this job pending. Do not log payloads or delay other entries.
            logger.warning("Diary snapshot unavailable. Retrying on a later iteration.")
            continue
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
    sync: WearableSync | None = None,
) -> None:
    def run_once() -> int:
        nonlocal diary_extractor
        try:
            processed = process_pending_once(
                session_factory=session_factory,
                request_batch_size=request_batch_size,
                diary_extractor=diary_extractor,
            )
            if diary_extractor is not None and get_settings().FEATURE_EXTRACTOR_VERSION == VERSION:
                owner = get_owner_user_id()
                processed += finalize_due_once(session_factory, owner, limit=request_batch_size)
                if sync is not None:
                    refreshed = refresh_previews_once(
                        session_factory, owner, limit=request_batch_size
                    )
                    if refreshed:
                        sync.wake()
                        processed += refreshed
            return processed
        except ProviderConfigurationError:
            # Pause until reconfigured and restarted. Keep the diary and
            # worker health endpoint available, and never log provider details.
            logger.error("Wearable extraction paused. Check provider configuration and restart.")
            diary_extractor = None
            return 0

    # The shutdown handler must also interrupt an idle diary loop before
    # it can wake and join the background importer.
    stop = Event()
    runtime = WorkerRuntime(
        run_once_fn=run_once,
        base_idle_sleep_seconds=base_idle_sleep_seconds,
        max_idle_sleep_seconds=max_idle_sleep_seconds,
        backoff_multiplier=backoff_multiplier,
        sleep_fn=stop.wait,
    )
    health_server = WorkerHealthServer(
        runtime=runtime,
        host=health_host,
        port=health_port,
    )

    sync_thread = (
        Thread(target=sync.run_forever, args=(stop,), name="wearable-sync") if sync else None
    )

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s. Worker will shut down after in-flight iteration.", signum)
        stop.set()
        runtime.request_shutdown()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("Starting diary worker loop.")
    health_server.start()
    try:
        if sync_thread:
            sync_thread.start()
        runtime.run_forever()
    finally:
        stop.set()
        if sync:
            sync.wake()
        if sync_thread and sync_thread.is_alive():
            sync_thread.join()
        health_server.stop()
    logger.info("Diary worker exited cleanly.")


Number = TypeVar("Number", int, float)


def _env_number(name: str, default: Number, minimum: float, maximum: float) -> Number:
    # Only missing overrides get defaults. Never include the input or conversion error in logs.
    try:
        value = type(default)(os.getenv(name, str(default)))
    except ValueError:
        pass
    else:
        if minimum <= value <= maximum:
            return value
    kind = "an integer" if isinstance(default, int) else "a number"
    raise RuntimeError(f"{name} must be {kind} between {minimum} and {maximum}.")


def main() -> int:
    base = _env_number(
        "WORKER_BASE_IDLE_SLEEP_SECONDS", DEFAULT_WORKER_BASE_IDLE_SLEEP_SECONDS, 0.1, 300
    )
    maximum = _env_number(
        "WORKER_MAX_IDLE_SLEEP_SECONDS", DEFAULT_WORKER_MAX_IDLE_SLEEP_SECONDS, 0.1, 300
    )
    if maximum < base:
        raise RuntimeError(
            "WORKER_MAX_IDLE_SLEEP_SECONDS must be at least WORKER_BASE_IDLE_SLEEP_SECONDS."
        )
    multiplier = _env_number("WORKER_BACKOFF_MULTIPLIER", DEFAULT_WORKER_BACKOFF_MULTIPLIER, 1, 10)
    batch = _env_number("WORKER_REQUEST_BATCH_SIZE", DEFAULT_WORKER_REQUEST_BATCH_SIZE, 1, 1000)
    port = _env_number("WORKER_HEALTH_PORT", DEFAULT_WORKER_HEALTH_PORT, 1, 65535)
    host = os.getenv("WORKER_HEALTH_HOST", DEFAULT_WORKER_HEALTH_HOST).strip()
    if len(host) > 253 or not all(
        re.fullmatch(r"[a-zA-Z0-9_-]{1,63}", label) for label in host.removesuffix(".").split(".")
    ):
        raise RuntimeError("WORKER_HEALTH_HOST must be a hostname or IPv4 address.")
    level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    if level not in logging.getLevelNamesMapping():
        raise RuntimeError("LOG_LEVEL must be a Python logging level such as INFO or WARNING.")
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    mode = validate_startup(require_owner_key=False).mode
    session_factory = build_session_factory()
    settings = get_settings()
    version = settings.FEATURE_EXTRACTOR_VERSION
    sync = None
    if mode == "google_health" and settings.GOOGLE_HEALTH_SYNC:
        # Even DEBUG diagnostics must not include HTTP queries or headers.
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.WARNING)
        sync = WearableSync(
            session_factory,
            get_owner_user_id(),
            GoogleHealthProvider.from_environment(),
            build_encryption_service(settings.APP_SECRET_ENCRYPTION_KEY),
            time_zone=settings.GOOGLE_HEALTH_TIME_ZONE,
        )
    run_worker(
        session_factory=session_factory,
        sync=sync,
        diary_extractor=(
            stored_window_extractor(session_factory, version=version)
            if version in SUPPORTED_VERSIONS
            else None
        ),
        base_idle_sleep_seconds=base,
        max_idle_sleep_seconds=maximum,
        backoff_multiplier=multiplier,
        request_batch_size=batch,
        health_host=host,
        health_port=port,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
