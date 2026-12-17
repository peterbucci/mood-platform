from datetime import UTC, datetime
from uuid import UUID

from app.db.demo import is_demo_database
from app.repositories.integration_settings_repository import IntegrationSettingsRepository
from app.schemas.wearables import WearableStatus
from app.services.google_health_service import SIGNALS
from app.settings import Settings
from app.startup import WearableMode


def wearable_status(
    repository: IntegrationSettingsRepository,
    owner_id: UUID,
    settings: Settings,
    mode: WearableMode,
) -> WearableStatus:
    """Read local evidence only. A connected state requires fresh Google Health consent (#131)."""
    database, has_legacy_setup = repository.wearable_configuration(owner_id)
    if is_demo_database(database):
        return WearableStatus(status="demo")
    if mode == "invalid_settings":
        return WearableStatus(status="invalid_settings")
    google = mode == "google_health"
    if google and (saved := repository.google_health_status(owner_id)):
        status, granted, expires = saved
        if status == "connected":
            if expires and expires <= datetime.now(UTC):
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
