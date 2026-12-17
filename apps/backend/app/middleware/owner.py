"""Authenticate the single owner before reading request bodies or opening a DB session."""

import os
import re
import secrets

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Retired provider callbacks and webhooks no longer accept unauthenticated requests.
GOOGLE_CALLBACK_PATH = "/google-health/oauth/callback"
PUBLIC_ROUTES = frozenset(
    {("GET", "/health/live"), ("GET", "/health/ready"), ("GET", GOOGLE_CALLBACK_PATH)}
)


def valid_owner_key(value: str) -> bool:
    return value != "replace-with-strong-random-value" and bool(
        re.fullmatch(r"[A-Za-z0-9_-]{32,128}", value)
    )


def _owner_error(scope: Scope) -> JSONResponse | None:
    expected = os.getenv("OWNER_API_KEY", "")
    if not valid_owner_key(expected):
        return JSONResponse({"detail": "Owner access unavailable."}, status_code=503)

    values = Headers(scope=scope).getlist("authorization")
    value = values[0] if len(values) == 1 else ""
    scheme, _, credential = value.partition(" ")
    if (
        scheme.lower() == "bearer"
        and credential.isascii()
        and secrets.compare_digest(credential, expected)
    ):
        return None
    return JSONResponse(
        {"detail": "Owner authorization required."},
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


class OwnerAccessMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        if scope["path"].rstrip("/") == GOOGLE_CALLBACK_PATH:
            # Uvicorn logs the original ASGI scope when the response starts. Keep
            # the code/state out of both that scope and generic request URLs.
            query = scope["query_string"]
            scope["query_string"] = b""
            scope = {**scope, "google_health_query": query}

        async def send_private(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        if (scope["method"], scope["path"]) not in PUBLIC_ROUTES:
            error = _owner_error(scope)
            if error is not None:
                await error(scope, receive, send_private)
                return
        await self._app(scope, receive, send_private)
