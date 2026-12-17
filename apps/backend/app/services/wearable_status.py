from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.db.demo import is_demo_database
from app.repositories.integration_settings_repository import IntegrationSettingsRepository
from app.schemas.wearables import ReadingSync, SetupIssue, WearableStatus
from app.services.google_health_service import SIGNALS
from app.settings import Settings
from app.startup import WearableMode


def wearable_status(
    repository: IntegrationSettingsRepository,
    owner_id: UUID,
    settings: Settings,
    mode: WearableMode,
    *,
    setup_issues: tuple[SetupIssue, ...] = (),
    now: datetime | None = None,
) -> WearableStatus:
    """Read local evidence only. Never contact Google when refreshing the phone view."""
    now = now or datetime.now(UTC)
    result = _connection_status(repository, owner_id, settings, mode, now)
    if result.status == "invalid_settings" and setup_issues:
        result.setup_issues = setup_issues
    if not result.google_health or not settings.GOOGLE_HEALTH_SYNC:
        return result
    granted = result.granted or []
    states = repository.sync_states(owner_id) if granted else {}
    result.sync = {}
    for signal in SIGNALS:
        if signal not in granted:
            result.sync[signal] = ReadingSync(status="denied")
            continue
        row = states.get(signal)
        if row is None:
            result.sync[signal] = ReadingSync(status="pending")
            continue
        if row.status == "denied":
            result.sync[signal] = ReadingSync(status="denied")
            continue
        reading = ReadingSync(
            status=row.status,
            last_success_at=row.last_success_at,
            latest_reading_at=row.latest_reading_at,
        )
        # A successful empty import still proves the worker was running.
        # Check the measurement age only when the import found data, including zero.
        if row.status in {"ok", "absent"}:
            freshness = timedelta(hours=36 if signal == "sleep" else 1)
            if not row.last_success_at or now - row.last_success_at > timedelta(hours=1):
                reading.status, reading.stale_reason = "stale", "sync"
            elif row.status == "ok" and (
                not row.latest_reading_at or now - row.latest_reading_at > freshness
            ):
                reading.status, reading.stale_reason = "stale", "reading"
        result.sync[signal] = reading
    return result


def _connection_status(
    repository: IntegrationSettingsRepository,
    owner_id: UUID,
    settings: Settings,
    mode: WearableMode,
    now: datetime,
) -> WearableStatus:
    database, has_legacy_setup = repository.wearable_configuration(owner_id)
    if is_demo_database(database):
        return WearableStatus(status="demo")
    if mode == "invalid_settings":
        return WearableStatus(status="invalid_settings")
    google = mode == "google_health"
    if google and (saved := repository.google_health_status(owner_id)):
        status, granted, expires = saved
        if status == "connected":
            if expires and expires <= now:
                return WearableStatus(status="reconnect_required", google_health=True, granted=[])
            return WearableStatus(
                status="connected" if set(granted) == set(SIGNALS) else "partial",
                google_health=True,
                granted=granted,
            )
        if status in {"denied", "reconnect_required"}:
            return WearableStatus(status=status, google_health=True, granted=[])

    legacy = has_legacy_setup or any(
        (
            settings.FITBIT_CLIENT_ID,
            settings.FITBIT_CLIENT_SECRET,
            settings.FITBIT_REDIRECT_URI,
            settings.FITBIT_SUBSCRIBER_ID,
            settings.FITBIT_WEBHOOK_SECRET,
        )
    )
    return WearableStatus(
        status="migration_required" if legacy else "disconnected",
        google_health=True if google else None,
        granted=[] if google else None,
    )
