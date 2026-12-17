"""Serve the isolated Expo walkthrough and a narrow set of real diary operations."""

import asyncio
import os
import re
import secrets
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import sqlalchemy as sa
import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.datastructures import MutableHeaders

from app.api.diary import router
from app.demo import DEMO_DATABASE, OWNER_ID, require_demo_database
from app.demo.enrichment import DemoDiaryService, process_pending
from app.demo.history import seed_history
from app.dependencies import get_diary_service
from app.middleware.owner import OwnerAccessMiddleware
from app.repositories.diary_repository import DiaryRepository
from app.schemas.predictors import VERSION
from app.startup import validate_startup

HOST = "127.0.0.1:8095"
ORIGIN = f"http://{HOST}"
DATABASE = f"postgresql+psycopg://walkthrough@/{DEMO_DATABASE}?host=/var/run/postgresql"
ROOT = Path(__file__).resolve().parents[2]
ENTRY = r"/api/diary/[0-9a-f-]{36}"
READS = {
    "/api/diary",
    "/api/diary/summary",
    "/api/diary/watch-coverage",
    "/api/diary/readings/latest",
    "/api/diary/prompts/report",
}


def configure() -> None:
    # Never migrate an inherited connection or reuse an owner's credentials.
    if os.getenv("WEARABLE_MODE") != "demo" or any(
        name in {"DATABASE_URL", "DEMO_DATABASE_URL", "OWNER_USER_ID", "OWNER_API_KEY"}
        or name.startswith(("GOOGLE_HEALTH_", "FITBIT_"))
        for name in os.environ
    ):
        raise RuntimeError("Use the dedicated demo Compose project without owner settings.")
    os.environ.update(
        DATABASE_URL=DATABASE,
        OWNER_USER_ID=str(OWNER_ID),
        OWNER_API_KEY=secrets.token_urlsafe(32),
        FEATURE_EXTRACTOR_VERSION=VERSION,
    )
    validate_startup(require_owner_key=True)


def initialize(engine: sa.Engine) -> None:
    with Session(engine) as session:
        require_demo_database(session)
        if session.scalar(sa.select(sa.func.current_user())) != "walkthrough":
            raise RuntimeError("Use the isolated walkthrough role.")
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    with Session(engine, autoflush=False) as session, session.begin():
        seed_history(session, owner_id=OWNER_ID, now=datetime.now(UTC))


def tick(engine: sa.Engine) -> None:
    with Session(engine, autoflush=False) as session, session.begin():
        process_pending(session, owner_id=OWNER_ID, now=datetime.now(UTC))


async def simulate(engine: sa.Engine) -> None:
    while True:
        await asyncio.sleep(2)
        await asyncio.to_thread(tick, engine)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure()
    engine = sa.create_engine(DATABASE, pool_pre_ping=True, hide_parameters=True)
    try:
        initialize(engine)
        app.state.engine = engine
        async with asyncio.TaskGroup() as tasks:
            job = tasks.create_task(simulate(engine))
            yield
            job.cancel()
    finally:
        engine.dispose()


def permitted(method: str, path: str) -> bool:
    if method == "GET":
        return path in READS or bool(re.fullmatch(ENTRY + r"(/readings)?", path))
    if method in ("PATCH", "DELETE"):
        return bool(re.fullmatch(ENTRY, path))
    return method == "POST" and path == "/api/diary"


def create_app(web: Path = ROOT / "web") -> FastAPI:
    # This entry point is separate from app.main. No OAuth, provider or export routers.
    app = FastAPI(lifespan=lifespan, openapi_url=None)
    api = FastAPI(openapi_url=None)
    api.add_middleware(OwnerAccessMiddleware)
    api.include_router(router)

    def diary() -> Iterator[DemoDiaryService]:
        with Session(app.state.engine, autoflush=False, expire_on_commit=False) as session:
            yield DemoDiaryService(DiaryRepository(session, OWNER_ID), VERSION)

    api.dependency_overrides[get_diary_service] = diary

    @app.middleware("http")
    async def local_only(request: Request, call_next) -> Response:
        headers = request.headers
        path = request.scope["path"]
        # A link from the GitHub guide opens the public shell. Its subsequent
        # data requests must originate from the local page itself.
        opening_guide_link = (
            request.method == "GET"
            and path in ("/", "/diary")
            and headers.get("sec-fetch-mode") == "navigate"
            and headers.get("sec-fetch-dest") == "document"
        )
        if (
            headers.getlist("host") != [HOST]
            or "authorization" in headers
            or (headers.get("sec-fetch-site") == "cross-site" and not opening_guide_link)
            or ("origin" in headers and headers.getlist("origin") != [ORIGIN])
        ):
            return Response(status_code=403)
        if path.startswith("/api"):
            if not permitted(request.method, path):
                return Response(status_code=404)
            if request.method != "GET" and headers.get("origin") != ORIGIN:
                return Response(status_code=403)
            # The browser never receives the ephemeral key. The mounted diary API
            # still checks its owner middleware on every allowed operation.
            MutableHeaders(scope=request.scope)["Authorization"] = (
                "Bearer " + os.environ["OWNER_API_KEY"]
            )
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'"
        )
        return response

    @app.get("/demo-ready")
    def ready() -> dict[str, bool]:
        return {"demo": True}

    app.mount("/api", api)

    @app.get("/")
    @app.get("/diary")
    @app.get("/diary/{entry_id}")
    @app.get("/trends")
    @app.get("/dashboard")
    @app.get("/capture")
    @app.get("/health")
    @app.get("/settings")
    def index() -> FileResponse:
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/", StaticFiles(directory=web))
    return app


if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=8095, access_log=False, proxy_headers=False)
