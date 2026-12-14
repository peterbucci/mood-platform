"""Isolated test clients and disposable PostgreSQL databases."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from app.db import session
from fastapi import FastAPI
from psycopg import sql
from sqlalchemy.engine import make_url


@pytest.fixture
def diary_alembic() -> Config:
    # An in-memory config keeps Alembic from replacing the pytest logging handlers.
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    return config


@pytest.fixture
def diary_database(monkeypatch: pytest.MonkeyPatch, diary_alembic: Config) -> Iterator[str]:
    """A fresh database at the last pre-diary revision, never the configured database."""
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        pytest.skip("Set DATABASE_URL to run PostgreSQL integration tests.")
    base = make_url(url).set(drivername="postgresql")
    name = f"mood_test_{uuid.uuid4().hex}"
    admin = base.set(database="postgres").render_as_string(hide_password=False)
    temporary = base.set(database=name).render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            monkeypatch.setenv("DATABASE_URL", temporary)
            session._session_factory.cache_clear()
            command.upgrade(diary_alembic, "20260309_000018")
            yield temporary
        finally:
            session._session_factory.cache_clear()
            connection.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture
def migrated_diary_database(diary_database: str, diary_alembic: Config) -> str:
    command.upgrade(diary_alembic, "head")
    return diary_database


@pytest.fixture
def legacy_app(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    """Exercise archived router behavior separately from the real, retired endpoints."""
    from unittest.mock import Mock

    from app.api import feature_requests, fitbit_oauth, fitbit_proxy, fitbit_webhook, settings
    from app.middleware.raw_body import RawBodyMiddleware
    from app.services.fitbit_webhook_ingestion_service import FitbitWebhookIngestionService

    def no_network(*args, **kwargs):
        pytest.fail("An archived router attempted an outbound request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    legacy = FastAPI()
    legacy.add_middleware(RawBodyMiddleware)
    for module in (feature_requests, fitbit_oauth, fitbit_proxy, fitbit_webhook, settings):
        legacy.include_router(module.router)
    legacy.dependency_overrides[fitbit_webhook.get_fitbit_webhook_ingestion_service] = lambda: Mock(
        spec=FitbitWebhookIngestionService
    )
    return legacy
