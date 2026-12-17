from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.diary import router as diary_router
from app.api.features import router as features_router
from app.api.google_health import router as google_health_router
from app.api.health import router as health_router
from app.api.labels import router as labels_router
from app.api.moods import router as moods_router
from app.api.owner import router as owner_router
from app.api.requests import router as requests_router
from app.api.wearables import router as wearables_router
from app.middleware.owner import OwnerAccessMiddleware
from app.startup import validate_startup


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[dict[str, object]]:
    startup = validate_startup(require_owner_key=True)
    yield {"wearable_mode": startup.mode, "setup_issues": startup.setup_issues}


app = FastAPI(title="Mood Platform API", lifespan=lifespan)
app.add_middleware(OwnerAccessMiddleware)
app.include_router(health_router)
app.include_router(owner_router)
app.include_router(moods_router)
app.include_router(diary_router)
app.include_router(wearables_router)
app.include_router(google_health_router)
app.include_router(features_router)
app.include_router(requests_router)
app.include_router(labels_router)
