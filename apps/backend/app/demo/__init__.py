"""Isolated synthetic walkthrough. Never imported by the owner's API or worker."""

from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Session

DEMO_DATABASE = "mood_demo_walkthrough"
OWNER_ID = UUID("ec7d9fb8-9d7c-44cd-9115-5984bd3f0a13")


def require_demo_database(session: Session) -> None:
    """Verify the actual connected database before seeding or simulating readings."""
    if session.scalar(sa.select(sa.func.current_database())) != DEMO_DATABASE:
        raise RuntimeError("This walkthrough requires its own mood_demo_walkthrough database.")
