"""Validate local configuration without opening a connection or exposing configured values."""

import logging
import os
import re
from typing import Literal, NamedTuple
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.db.demo import is_demo_database
from app.db.session import get_database_url_from_env
from app.middleware.owner import GOOGLE_CALLBACK_PATH, valid_owner_key
from app.schemas.diary import CheckIn
from app.schemas.wearables import SetupIssue
from app.services.encryption_service import EncryptionService, EncryptionServiceConfigurationError
from app.services.mood_entry_service import get_owner_user_id

logger = logging.getLogger(__name__)
WearableMode = Literal["diary", "demo", "google_health", "invalid_settings"]


class StartupStatus(NamedTuple):
    mode: WearableMode
    setup_issues: tuple[SetupIssue, ...] = ()


def _database_name() -> str:
    try:
        url = make_url(get_database_url_from_env())
        if (
            url.drivername == "postgresql+psycopg"
            and url.database
            and "dbname" not in url.query
            and (url.port is None or 1 <= url.port <= 65535)
        ):
            return url.database
    except (ArgumentError, ValueError):
        # The parser's exception can include the whole connection string.
        pass
    raise RuntimeError("Set DATABASE_URL to a PostgreSQL URL with a database name in its path.")


def _valid_redirect(uri: str) -> bool:
    # Keep a single, plain callback path. Reject controls before urlsplit can strip them.
    if not re.fullmatch(r"[A-Za-z0-9.:/_~\[\]-]+", uri):
        return False
    try:
        parts = urlsplit(uri)
        host = parts.hostname or ""
        if parts.port == 0 or parts.netloc.endswith(":"):
            return False
        if "[" in parts.netloc and not re.fullmatch(r"\[::1\](?::[0-9]+)?", parts.netloc):
            return False
    except ValueError:
        return False
    if parts.path != GOOGLE_CALLBACK_PATH:
        return False
    if host in {"localhost", "127.0.0.1", "::1"}:
        return parts.scheme in {"http", "https"}
    # Only HTTPS DNS names outside loopback. Registration is checked during OAuth, not here.
    labels = host.split(".")
    return (
        parts.scheme == "https"
        and len(host) <= 253
        and len(labels) >= 2
        and labels[-1].isalpha()
        and not host.endswith(".googleusercontent.com")
        and host != "googleusercontent.com"
        and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
    )


def _google_errors() -> dict[SetupIssue, str]:
    # Only the allowlisted codes leave startup. Keep diagnostic text in the server log.
    errors: dict[SetupIssue, str] = {}
    sync = os.getenv("GOOGLE_HEALTH_SYNC", "false").strip().lower()
    if sync not in {"true", "false"}:
        errors["sync"] = "Set GOOGLE_HEALTH_SYNC to true or false."
    if sync == "true":
        try:
            zone = os.getenv("GOOGLE_HEALTH_TIME_ZONE", "UTC").strip()
            if len(zone) > 100:
                raise ValueError()
            CheckIn.valid_zone(zone)
        except (ValueError, OSError):
            errors["time_zone"] = "Set GOOGLE_HEALTH_TIME_ZONE to a valid IANA time zone."
    for issue, name in (
        ("client_id", "GOOGLE_HEALTH_CLIENT_ID"),
        ("client_secret", "GOOGLE_HEALTH_CLIENT_SECRET"),
    ):
        if not re.fullmatch(r"[!-~]+", os.getenv(name, "")):
            errors[issue] = f"Set {name} to a nonempty OAuth credential without whitespace."
    if not _valid_redirect(os.getenv("GOOGLE_HEALTH_REDIRECT_URI", "")):
        errors["redirect_uri"] = (
            f"Set GOOGLE_HEALTH_REDIRECT_URI to the registered HTTPS {GOOGLE_CALLBACK_PATH} "
            "(HTTP only on loopback)."
        )
    key = os.getenv("APP_SECRET_ENCRYPTION_KEY", "")
    try:
        EncryptionService(encryption_key=key)
    except EncryptionServiceConfigurationError:
        errors["encryption_key"] = "Set APP_SECRET_ENCRYPTION_KEY to a valid Fernet key."
    else:
        # Fernet's decoder can silently ignore extra bytes after the padding.
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}=", key):
            errors["encryption_key"] = (
                "Use only the URL-safe Fernet key in APP_SECRET_ENCRYPTION_KEY."
            )
    return errors


def validate_startup(*, require_owner_key: bool) -> StartupStatus:
    """Reject unsafe core settings. Isolate optional provider failures from diary access."""
    if require_owner_key and not valid_owner_key(os.getenv("OWNER_API_KEY", "")):
        raise RuntimeError(
            "Set OWNER_API_KEY to a private random token of 32-128 ASCII letters, digits, "
            "underscores or hyphens. See docs/backend/owner-access.md."
        )
    try:
        get_owner_user_id()
    except RuntimeError:
        raise RuntimeError("Set OWNER_USER_ID to a valid UUID or leave it unset.") from None
    demo = is_demo_database(_database_name())
    mode = os.getenv("WEARABLE_MODE", "diary").strip()
    if mode not in {"diary", "demo", "google_health"}:
        raise RuntimeError("Set WEARABLE_MODE to diary, demo or google_health.")
    if mode == "demo" and not demo:
        raise RuntimeError(
            "WEARABLE_MODE=demo requires a dedicated mood_demo database in DATABASE_URL."
        )
    if demo:
        if mode == "google_health":
            logger.error("Google Health disabled on a demo database. Set WEARABLE_MODE=demo.")
        return StartupStatus("demo")
    if mode == "diary":
        return StartupStatus("diary")
    if errors := _google_errors():
        logger.error(
            "Google Health disabled. %s Fix settings and restart.", " ".join(errors.values())
        )
        return StartupStatus("invalid_settings", tuple(errors))
    return StartupStatus("google_health")
