from uuid import UUID

from app.db.demo import is_demo_database
from app.repositories.integration_settings_repository import IntegrationSettingsRepository
from app.schemas.wearables import WearableStatus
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
    if has_legacy_setup or any(
        (
            settings.FITBIT_CLIENT_ID,
            settings.FITBIT_CLIENT_SECRET,
            settings.FITBIT_REDIRECT_URI,
            settings.FITBIT_SUBSCRIBER_ID,
            settings.FITBIT_WEBHOOK_SECRET,
        )
    ):
        return WearableStatus(status="migration_required")
    return WearableStatus(status="disconnected")
