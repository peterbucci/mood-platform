"""Single-owner Google Health consent and serialized, server-only credential use."""

import hashlib
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import httpx

from app.db.models import GoogleHealthConnection
from app.repositories.google_health_repository import GoogleHealthRepository
from app.schemas.wearable import Signal
from app.schemas.wearables import Revocation
from app.services.encryption_service import EncryptionService, EncryptionServiceDecryptError
from app.services.google_health_provider import GoogleHealthProvider, ProviderError, TokenGrant
from app.startup import WearableMode

SIGNALS: tuple[Signal, ...] = ("steps", "heart_rate", "sleep")
CallbackResult = Literal["connected", "partial", "denied", "invalid", "failed"]


class GoogleHealthDisabled(Exception):
    """Only use the provider in a configured, personal Google Health deployment."""


def _clear_attempt(row: GoogleHealthConnection) -> None:
    row.state_digest = row.state_expires_at = row.verifier_encrypted = None


def _clear_grant(row: GoogleHealthConnection, status: str) -> None:
    row.grant_id = None
    row.status = status
    row.granted = []
    row.access_encrypted = row.refresh_encrypted = None
    row.expires_at = row.refresh_expires_at = None


def _digest(state: str) -> str:
    return hashlib.sha256(state.encode("ascii")).hexdigest()


class GoogleHealthService:
    def __init__(
        self,
        repository: GoogleHealthRepository,
        provider: GoogleHealthProvider,
        encryption: EncryptionService,
        *,
        mode: WearableMode,
        clock: Callable[[], datetime] | None = None,
        expected_grant: UUID | None = None,
    ) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._mode = mode
        self._repository = repository
        self._provider = provider
        self._encryption = encryption
        self._expected_grant = expected_grant

    @property
    def owner(self) -> UUID:
        return self._repository.owner

    def _seal(self, purpose: str, value: str) -> str:
        return self._encryption.encrypt_value(f"{self._repository.owner}:{purpose}:{value}")

    def _open(self, purpose: str, value: str | None) -> str:
        prefix = f"{self._repository.owner}:{purpose}:"
        plaintext = self._encryption.decrypt_value(value or "")
        if not plaintext.startswith(prefix):
            raise EncryptionServiceDecryptError()
        return plaintext[len(prefix) :]

    def _require_enabled(self) -> None:
        if self._mode != "google_health" or self._repository.is_demo():
            raise GoogleHealthDisabled()

    def start(self) -> str:
        self._require_enabled()
        with self._repository.locked(create=True) as row:
            assert row is not None
            state = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(64)
            row.state_digest = _digest(state)
            row.state_expires_at = self._clock() + timedelta(minutes=10)
            row.verifier_encrypted = self._seal("verifier", verifier)
            return self._provider.authorization_url(state, verifier)

    def finish(self, state: str, code: str | None, error: str | None) -> CallbackResult:
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", state):
            return "invalid"
        self._require_enabled()
        with self._repository.locked() as row:
            if not row or not secrets.compare_digest(row.state_digest or "", _digest(state)):
                return "invalid"
            # Consume the attempt even if exchange fails. A replacement attempt is
            # independent of an earlier working grant until it succeeds.
            expires = row.state_expires_at
            verifier = row.verifier_encrypted
            _clear_attempt(row)
            if not expires or expires <= self._clock():
                return "invalid"
            try:
                proof = self._open("verifier", verifier)
                if error is not None:
                    return self._deny(row) if error == "access_denied" else "failed"
                if not code:
                    return "invalid"
                grant = self._provider.exchange(code, proof)
            except (EncryptionServiceDecryptError, ProviderError):
                return "failed"
            if not grant.granted:
                return self._deny(row)
            # Never pair a new Google account with a previous account's refresh token.
            if not grant.refresh_token:
                return "failed"
            row.refresh_expires_at = None
            row.grant_id = uuid4()
            self._save(row, grant, grant.granted)
            return "connected" if len(row.granted) == len(SIGNALS) else "partial"

    @staticmethod
    def _deny(row: GoogleHealthConnection) -> CallbackResult:
        if row.status != "connected":
            _clear_grant(row, "denied")
        return "denied"

    def _save(
        self, row: GoogleHealthConnection, grant: TokenGrant, granted: frozenset[str]
    ) -> None:
        now = self._clock()
        row.status = "connected"
        row.granted = [name for name in SIGNALS if name in granted]
        row.access_encrypted = self._seal("access", grant.access_token)
        row.expires_at = now + timedelta(seconds=grant.expires_in)
        if grant.refresh_token:
            row.refresh_encrypted = self._seal("refresh", grant.refresh_token)
        if grant.refresh_token_expires_in is not None:
            row.refresh_expires_at = now + timedelta(seconds=grant.refresh_token_expires_in)

    def unlink(self) -> Revocation:
        self._require_enabled()
        # The upsert also waits for an uncommitted first start for this owner.
        with self._repository.locked(create=True) as row:
            assert row is not None
            encrypted = row.refresh_encrypted
            _clear_attempt(row)
            _clear_grant(row, "disconnected")
            if not encrypted:
                return "not_needed"
            try:
                if self._provider.revoke(self._open("refresh", encrypted)):
                    return "confirmed"
            except (EncryptionServiceDecryptError, ProviderError):
                pass
            return "unconfirmed"

    def _renew(self, row: GoogleHealthConnection) -> None:
        grant = self._provider.refresh(self._open("refresh", row.refresh_encrypted))
        granted = frozenset(row.granted)
        if grant.granted is not None:
            granted &= grant.granted
        if not granted:
            _clear_grant(row, "denied")
            return
        self._save(row, grant, granted)

    def run_read(
        self,
        signal: str,
        operation: Callable[[str], httpx.Response],
        *,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> httpx.Response | None:
        """Run a bounded server-side read under the same lock as unlink and refresh.

        Return None on cancellation or unavailable consent. Exit the lock normally to
        commit rotated credentials even if the next network read is cancelled or fails.
        """
        self._require_enabled()
        with self._repository.locked() as row:
            if not row or row.status != "connected" or signal not in row.granted:
                return None
            # Never continue a paged read under a replacement consent.
            if self._expected_grant is not None and row.grant_id != self._expected_grant:
                return None
            now = self._clock()
            if row.refresh_expires_at and now >= row.refresh_expires_at:
                _clear_grant(row, "reconnect_required")
                return None
            try:
                renewed = not row.expires_at or row.expires_at <= now + timedelta(seconds=60)
                if renewed:
                    if cancelled():
                        return None
                    self._renew(row)
                if signal not in row.granted or cancelled():
                    return None
                result = operation(self._open("access", row.access_encrypted))
                if result.status_code == 401 and not renewed:
                    if cancelled():
                        return None
                    self._renew(row)
                    if signal not in row.granted or cancelled():
                        return None
                    result = operation(self._open("access", row.access_encrypted))
                if result.status_code != 401:
                    return result
                _clear_grant(row, "reconnect_required")
                return None
            except EncryptionServiceDecryptError:
                _clear_grant(row, "reconnect_required")
                return None
            except ProviderError as exc:
                if exc.permanent:
                    _clear_grant(row, "reconnect_required")
                    return None
            except httpx.HTTPError:
                pass
        raise ProviderError()
