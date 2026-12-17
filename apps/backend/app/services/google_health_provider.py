"""Google Health OAuth transport. Only the server handles codes and token responses."""

import base64
import hashlib
import os
import re
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_REVOKE_URL = "https://oauth2.googleapis.com/revoke"

# Google grants access by category. Only map permissions needed by the three diary signals.
_SCOPES = {
    "steps": "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "heart_rate": "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "sleep": "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
}


class ProviderError(Exception):
    def __init__(self, *, permanent: bool = False) -> None:
        super().__init__("Google Health authorization failed.")
        self.permanent = permanent


@dataclass(frozen=True, repr=False)
class TokenGrant:
    access_token: str
    refresh_token: str | None
    expires_in: int
    granted: frozenset[str] | None
    refresh_token_expires_in: int | None = None


def _token(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]+", value):
        raise ProviderError()
    return value


def _seconds(value: object) -> int:
    if type(value) is not int or not 0 < value < 2**31:
        raise ProviderError()
    return value


class GoogleHealthProvider:
    @classmethod
    def from_environment(cls) -> "GoogleHealthProvider":
        return cls(
            os.environ["GOOGLE_HEALTH_CLIENT_ID"],
            os.environ["GOOGLE_HEALTH_CLIENT_SECRET"],
            os.environ["GOOGLE_HEALTH_REDIRECT_URI"],
        )

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._transport = transport

    def authorization_url(self, state: str, verifier: str) -> str:
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "response_type": "code",
                "scope": " ".join(_SCOPES.values()),
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        return f"{_AUTH_URL}?{query}"

    def exchange(self, code: str, verifier: str) -> TokenGrant:
        return self._request_grant(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": self._redirect_uri,
            }
        )

    def refresh(self, refresh_token: str) -> TokenGrant:
        return self._request_grant({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def revoke(self, refresh_token: str) -> bool:
        # Local deletion must still complete when remote revocation cannot be confirmed.
        try:
            return self._post(_REVOKE_URL, {"token": refresh_token}).status_code == 200
        except ProviderError:
            return False

    def _post(self, url: str, fields: dict[str, str]) -> httpx.Response:
        try:
            with httpx.Client(
                transport=self._transport, timeout=5.0, follow_redirects=False, trust_env=False
            ) as client:
                return client.post(url, data=fields)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            # Never chain a transport exception carrying request or response data.
            pass
        raise ProviderError()

    def _request_grant(self, fields: dict[str, str]) -> TokenGrant:
        response = self._post(
            _TOKEN_URL,
            {**fields, "client_id": self._client_id, "client_secret": self._client_secret},
        )
        try:
            payload = response.json()
        except (ValueError, RecursionError):
            payload = None
        if not isinstance(payload, dict):
            raise ProviderError()
        if response.status_code != 200 or "error" in payload:
            invalid = response.status_code in {400, 401} and payload.get("error") == "invalid_grant"
            raise ProviderError(permanent=invalid)
        if payload.get("token_type") != "Bearer":
            raise ProviderError()

        # Only a refresh may inherit previously granted permissions. Never infer a grant
        # from requested scopes or from the browser callback.
        granted = None
        if "scope" in payload or fields["grant_type"] == "authorization_code":
            scope = payload.get("scope")
            if not isinstance(scope, str):
                raise ProviderError()
            accepted = set(scope.split())
            granted = frozenset(name for name, url in _SCOPES.items() if url in accepted)
        return TokenGrant(
            access_token=_token(payload.get("access_token")),
            refresh_token=_token(payload["refresh_token"]) if "refresh_token" in payload else None,
            expires_in=_seconds(payload.get("expires_in")),
            granted=granted,
            refresh_token_expires_in=(
                _seconds(payload["refresh_token_expires_in"])
                if "refresh_token_expires_in" in payload
                else None
            ),
        )
