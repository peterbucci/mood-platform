from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.dependencies import get_integration_settings_repository
from app.repositories.integration_settings_repository import (
    IntegrationSettingsRepository,
    IntegrationSettingsRepositoryError,
)
from app.schemas.wearables import WearableStatus
from app.services.mood_entry_service import get_owner_user_id
from app.services.wearable_status import wearable_status
from app.settings import get_settings

router = APIRouter(tags=["wearables"])


@router.get("/wearables/status", response_model_exclude_none=True)
def get_wearable_status(
    request: Request,
    repository: Annotated[
        IntegrationSettingsRepository, Depends(get_integration_settings_repository)
    ],
) -> WearableStatus:
    try:
        return wearable_status(
            repository,
            get_owner_user_id(),
            get_settings(),
            request.state.wearable_mode,
            setup_issues=request.state.setup_issues,
        )
    except IntegrationSettingsRepositoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wearable status is unavailable.",
        ) from exc


# Keep old clients from starting an operation or retrying it indefinitely. These handlers
# have no provider, database, body or query dependencies and never redirect the caller.
@router.api_route("/fitbit/oauth/start", methods=["GET", "POST"], include_in_schema=False)
@router.get("/fitbit/oauth/callback", include_in_schema=False)
@router.get("/fitbit/oauth/status", include_in_schema=False)
@router.post("/fitbit/oauth/unlink", include_in_schema=False)
@router.get("/fitbit/proxy", include_in_schema=False)
@router.api_route("/fitbit/webhook", methods=["GET", "POST"], include_in_schema=False)
@router.api_route("/settings/fitbit", methods=["GET", "PUT"], include_in_schema=False)
@router.post("/features/request", include_in_schema=False)
def retired_fitbit_operation() -> None:
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Fitbit integration has retired. Use the diary for check-ins.",
    )
