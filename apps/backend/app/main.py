from fastapi import FastAPI

from app.api.diary import router as diary_router
from app.api.feature_requests import router as feature_requests_router
from app.api.features import router as features_router
from app.api.fitbit_oauth import router as fitbit_oauth_router
from app.api.fitbit_proxy import router as fitbit_proxy_router
from app.api.fitbit_webhook import router as fitbit_webhook_router
from app.api.health import router as health_router
from app.api.labels import router as labels_router
from app.api.moods import router as moods_router
from app.api.owner import router as owner_router
from app.api.requests import router as requests_router
from app.api.settings import router as settings_router
from app.middleware.owner import OwnerAccessMiddleware
from app.middleware.raw_body import RawBodyMiddleware

app = FastAPI(title="Mood Platform API")
app.add_middleware(RawBodyMiddleware)
# The last middleware registered runs first, before request bodies are buffered.
app.add_middleware(OwnerAccessMiddleware)
app.include_router(health_router)
app.include_router(owner_router)
app.include_router(moods_router)
app.include_router(diary_router)
app.include_router(feature_requests_router)
app.include_router(features_router)
app.include_router(requests_router)
app.include_router(settings_router)
app.include_router(fitbit_oauth_router)
app.include_router(fitbit_proxy_router)
app.include_router(fitbit_webhook_router)
app.include_router(labels_router)
