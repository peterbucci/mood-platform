"""Check the running diary containers before consent. Never call a provider."""

import argparse
import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import sqlalchemy as sa
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.orm import Session

from app.db.demo import is_demo_database
from app.db.session import _session_factory
from app.middleware.owner import GOOGLE_CALLBACK_PATH
from app.questionnaires import registry
from app.repositories.diary_repository import DiaryRepository
from app.schemas.diary import CheckIn
from app.services.diary_service import DiaryService
from app.settings import get_settings
from app.startup import validate_startup


async def _check_routes(*, worker: bool = False) -> bool:
    """Use container loopback only, with no redirects, proxy or URL logging."""
    if validate_startup(require_owner_key=not worker).mode != "google_health":
        return False
    port = 3001 if worker else 8000
    async with httpx.AsyncHTTPTransport(trust_env=False) as transport:

        async def get(path: str, *, owner: bool = False) -> httpx.Response:
            headers = {"Authorization": f"Bearer {os.environ['OWNER_API_KEY']}"} if owner else {}
            request = httpx.Request("GET", f"http://127.0.0.1:{port}{path}", headers=headers)
            async with asyncio.timeout(5):
                response = await transport.handle_async_request(request)
                await response.aread()
            return response

        if worker:
            health = await get("/healthz")
            return health.status_code == 200 and health.json().get("status") == "ok"

        if (await get("/wearables/status")).status_code != 401:
            return False
        status = await get("/wearables/status", owner=True)
        if status.status_code != 200:
            return False
        body = status.json()
        if (
            body.get("google_health") is not True
            or body.get("granted") != []
            or body.get("status")
            not in {"disconnected", "migration_required", "denied", "reconnect_required"}
        ):
            return False
        callback = await get(f"{GOOGLE_CALLBACK_PATH}?state=invalid-probe&error=access_denied")
        return (
            callback.status_code == 400
            and callback.headers.get("cache-control") == "no-store"
            and "invalid-probe" not in callback.text
            and "access_denied" not in callback.text
        )


def _check_diary(connection: sa.Connection) -> bool:
    # Commit the service's own savepoint, never the caller's outer transaction.
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        diary = DiaryService(
            DiaryRepository(session, uuid4()), get_settings().FEATURE_EXTRACTOR_VERSION
        )
        now = datetime.now(UTC)
        entry = diary.submit(
            CheckIn(
                client_event_id=uuid4(),
                questionnaire_version=registry.current,
                observed_at=now,
                answered_at=now,
                time_zone="UTC",
                source="personal",
                pleasantness=4,
                activation=4,
                energy=4,
                stress=4,
            )
        )
        return diary.get(entry.id) == entry


def main(*, worker: bool = False) -> int:
    stage = "worker mode and health" if worker else "Google Health mode, owner access and callback"
    try:
        if not asyncio.run(_check_routes(worker=worker)):
            raise RuntimeError
        if worker:
            print("Google Health worker is healthy.")
            return 0
        stage = "non-demo database and migrations"
        with _session_factory()() as outer:
            connection = outer.connection()
            if is_demo_database(connection.scalar(sa.select(sa.func.current_database()))):
                raise RuntimeError
            migrations = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
            if (
                MigrationContext.configure(connection).get_current_revision()
                != migrations.get_current_head()
            ):
                raise RuntimeError
            stage = "synthetic diary check-in"
            if not _check_diary(connection):
                raise RuntimeError
            outer.rollback()
    except Exception:
        # Exceptions can contain response bodies, database URLs or other private data.
        print(f"Google Health preflight failed during {stage}.")
        return 1
    print("Google Health preflight passed. Synthetic diary check-in rolled back.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", action="store_true")
    raise SystemExit(main(worker=parser.parse_args().worker))
