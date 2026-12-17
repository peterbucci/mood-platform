from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.schemas.wearable import Signal

Revocation = Literal["confirmed", "unconfirmed", "not_needed"]
SetupIssue = Literal[
    "client_id", "client_secret", "redirect_uri", "encryption_key", "sync", "time_zone"
]


class GoogleAuthorization(BaseModel):
    authorization_url: str


class GoogleDisconnect(BaseModel):
    revocation: Revocation


class ReadingSync(BaseModel):
    status: Literal["ok", "absent", "denied", "unsupported", "error", "pending", "stale"]
    stale_reason: Literal["sync", "reading"] | None = None
    last_success_at: datetime | None = None
    latest_reading_at: datetime | None = None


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
    setup_issues: tuple[SetupIssue, ...] | None = None
    google_health: Literal[True] | None = None
    granted: list[Signal] | None = None
    sync: dict[Signal, ReadingSync] | None = None
