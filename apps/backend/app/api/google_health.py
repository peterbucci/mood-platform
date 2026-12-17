"""The browser callback uses the owner-bound, single-use state instead of the diary key."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import QueryParams

from app.dependencies import get_google_health_service
from app.middleware.owner import GOOGLE_CALLBACK_PATH
from app.schemas.wearables import GoogleAuthorization, GoogleDisconnect
from app.services.google_health_service import (
    CallbackResult,
    GoogleHealthDisabled,
    GoogleHealthService,
)


def _require_google_mode(request: Request) -> None:
    if request.state.wearable_mode != "google_health":
        raise HTTPException(409, "Google Health is unavailable in this mode.")


router = APIRouter(tags=["wearables"], dependencies=[Depends(_require_google_mode)])
Service = Annotated[GoogleHealthService, Depends(get_google_health_service)]


@contextmanager
def _handle_errors() -> Iterator[None]:
    try:
        yield
    except GoogleHealthDisabled:
        raise HTTPException(409, "Google Health is unavailable in this mode.") from None
    except SQLAlchemyError:
        raise HTTPException(503, "Google Health is temporarily unavailable.") from None


@router.post("/google-health/oauth/start")
def start(service: Service) -> GoogleAuthorization:
    with _handle_errors():
        return GoogleAuthorization(authorization_url=service.start())


@router.post("/google-health/oauth/unlink")
def unlink(service: Service) -> GoogleDisconnect:
    with _handle_errors():
        return GoogleDisconnect(revocation=service.unlink())


_MESSAGES: dict[CallbackResult, tuple[int, str]] = {
    "connected": (200, "Google Health is connected."),
    "partial": (200, "Google Health is connected with some permissions."),
    "denied": (400, "No new permissions were granted. Your diary is still available."),
    "invalid": (400, "This link is invalid or has expired. Start again in the app."),
    "failed": (503, "We couldn't save new permissions. Please try connecting again."),
}


def _complete(query: QueryParams, service: GoogleHealthService) -> CallbackResult:
    if len(query.getlist("state")) != 1:
        return "invalid"
    if len(query.getlist("code")) + len(query.getlist("error")) != 1:
        return "invalid"
    value = query.get("code", query.get("error", ""))
    if not value or len(value) > 4096 or not value.isascii() or not value.isprintable():
        return "invalid"
    return service.finish(query["state"], query.get("code"), query.get("error"))


@router.get(GOOGLE_CALLBACK_PATH, response_class=HTMLResponse)
def callback(request: Request, service: Service) -> HTMLResponse:
    with _handle_errors():
        result = _complete(QueryParams(request.scope.pop("google_health_query")), service)
    status, message = _MESSAGES[result]
    # Fixed copy only. Never reflect provider content or send a key back to the browser.
    return HTMLResponse(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Watch connection</title>"
        "<style>body{font:1.1rem/1.55 system-ui;margin:12vh auto;padding:0 8%;max-width:32rem;"
        "color:#183935;background:#f8faf7}h1{font-size:1.5rem}</style>"
        f"<main><h1>{message}</h1>"
        "<p>Close this tab and return to Watch connection in Settings.</p></main></html>",
        status_code=status,
        headers={
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; "
                "base-uri 'none'; frame-ancestors 'none'"
            ),
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        },
    )
