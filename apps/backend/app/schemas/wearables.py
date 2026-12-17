from typing import Literal

from pydantic import BaseModel

Revocation = Literal["confirmed", "unconfirmed", "not_needed"]


class GoogleAuthorization(BaseModel):
    authorization_url: str


class GoogleDisconnect(BaseModel):
    revocation: Revocation


class WearableStatus(BaseModel):
    status: Literal[
        "disconnected",
        "migration_required",
        "demo",
        "invalid_settings",
        "connected",
        "partial",
        "denied",
        "reconnect_required",
    ]
    google_health: Literal[True] | None = None
    granted: list[Literal["steps", "heart_rate", "sleep"]] | None = None
