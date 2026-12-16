from typing import Literal

from pydantic import BaseModel


class WearableStatus(BaseModel):
    status: Literal["disconnected", "migration_required", "demo", "invalid_settings", "connected"]
