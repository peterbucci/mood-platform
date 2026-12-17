"""Exercise Google's OAuth wire format without a live account or network."""

import base64
import hashlib
import logging
from collections.abc import Callable
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from app.services.google_health_provider import GoogleHealthProvider, ProviderError

_CALLBACK = "https://diary.example.test/google/callback"
_STEPS = "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly"
_HEART = "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly"
_SLEEP = "https://www.googleapis.com/auth/googlehealth.sleep.readonly"


def _provider(
    handler: Callable[[httpx.Request], httpx.Response], secret: str = "synthetic"
) -> GoogleHealthProvider:
    return GoogleHealthProvider(
        "test-client", secret, _CALLBACK, transport=httpx.MockTransport(handler)
    )


def _payload() -> dict[str, object]:
    return {"token_type": "Bearer", "access_token": token_urlsafe(), "expires_in": 3600}


def _form(request: httpx.Request, endpoint: str) -> dict[str, list[str]]:
    assert request.method == "POST"
    assert str(request.url) == f"https://oauth2.googleapis.com/{endpoint}"
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert "authorization" not in request.headers
    assert all(0 < seconds <= 10 for seconds in request.extensions["timeout"].values())
    return parse_qs(request.content.decode(), strict_parsing=True)


def test_browser_consent_requests_only_read_access_with_pkce() -> None:
    secret, state, verifier = token_urlsafe(), token_urlsafe(), token_urlsafe(64)
    provider = GoogleHealthProvider("test-client", secret, _CALLBACK)
    url = provider.authorization_url(state, verifier)
    assert secret not in url and verifier not in url
    parts = urlsplit(url)
    assert parts._replace(query="").geturl() == "https://accounts.google.com/o/oauth2/v2/auth"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    query = parse_qs(parts.query)
    (scopes,) = query.pop("scope")
    assert sorted(scopes.split()) == sorted([_STEPS, _HEART, _SLEEP])
    assert query == {
        "client_id": ["test-client"],
        "redirect_uri": [_CALLBACK],
        "response_type": ["code"],
        "access_type": ["offline"],
        "prompt": ["consent"],
        "state": [state],
        "code_challenge_method": ["S256"],
        "code_challenge": [challenge.decode()],
    }


def test_exchange_accepts_partial_consent_and_discards_unrelated_scopes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    secret, code, verifier = token_urlsafe(), "code/+=" + token_urlsafe(), token_urlsafe(64)
    access, refresh = token_urlsafe(), token_urlsafe()

    def exchange(request: httpx.Request) -> httpx.Response:
        assert _form(request, "token") == {
            "client_id": ["test-client"],
            "client_secret": [secret],
            "grant_type": ["authorization_code"],
            "code": [code],
            "code_verifier": [verifier],
            "redirect_uri": [_CALLBACK],
        }
        return httpx.Response(
            200,
            json={
                **_payload(),
                "access_token": access,
                "refresh_token": refresh,
                "refresh_token_expires_in": 604800,
                "scope": f"{_STEPS} email {_SLEEP} {_HEART}.other",
            },
        )

    grant = _provider(exchange, secret).exchange(code, verifier)
    assert grant.granted == frozenset({"steps", "sleep"})
    assert (grant.access_token, grant.expires_in) == (access, 3600)
    assert (grant.refresh_token, grant.refresh_token_expires_in) == (refresh, 604800)
    for sensitive in (secret, code, verifier, access, refresh):
        assert sensitive not in caplog.text + repr(grant)


@pytest.mark.parametrize(
    ("extra", "expected"),
    [({}, None), ({"scope": ""}, frozenset()), ({"scope": _HEART}, frozenset({"heart_rate"}))],
)
def test_refresh_distinguishes_omitted_scope_from_removed_permissions(
    extra: dict[str, str], expected: frozenset[str] | None
) -> None:
    secret, refresh = token_urlsafe(), token_urlsafe()

    def renew(request: httpx.Request) -> httpx.Response:
        assert _form(request, "token") == {
            "client_id": ["test-client"],
            "client_secret": [secret],
            "grant_type": ["refresh_token"],
            "refresh_token": [refresh],
        }
        return httpx.Response(200, json={**_payload(), **extra})

    grant = _provider(renew, secret).refresh(refresh)
    assert grant.granted == expected
    assert grant.refresh_token is None and grant.refresh_token_expires_in is None


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"scope": None},
        {"scope": [_STEPS]},
        {"scope": _STEPS, "token_type": "unknown"},
        {"scope": _STEPS, "access_token": "bad\r\nvalue"},
        {"scope": _STEPS, "refresh_token": ""},
        {"scope": _STEPS, "expires_in": True},
        {"scope": _STEPS, "expires_in": 0},
        {"scope": _STEPS, "expires_in": "3600"},
        {"scope": _STEPS, "refresh_token_expires_in": 2**64},
    ],
)
def test_exchange_rejects_incomplete_or_malformed_grants(extra: dict[str, object]) -> None:
    provider = _provider(lambda _: httpx.Response(200, json={**_payload(), **extra}))
    with pytest.raises(ProviderError):
        provider.exchange(token_urlsafe(), token_urlsafe())


@pytest.mark.parametrize(
    ("status", "error", "permanent"),
    [(400, "invalid_grant", True), (400, "invalid_client", False), (503, "invalid_grant", False)],
)
def test_only_invalid_grant_requires_reconnection(
    status: int, error: str, permanent: bool, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    refresh = token_urlsafe()
    provider = _provider(
        lambda _: httpx.Response(status, json={"error": error, "error_description": refresh})
    )
    with pytest.raises(ProviderError) as failure:
        provider.refresh(refresh)
    assert failure.value.permanent is permanent
    assert refresh not in str(failure.value) + caplog.text


@pytest.mark.parametrize("failure", ["timeout", "redirect", "invalid_json"])
def test_transport_failures_are_sanitized_and_never_follow_redirects(failure: str) -> None:
    refresh = token_urlsafe()

    def fail(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "oauth2.googleapis.com"
        if failure == "timeout":
            raise httpx.ReadTimeout(refresh, request=request)
        if failure == "redirect":
            return httpx.Response(307, headers={"location": "https://untrusted.example.test/"})
        return httpx.Response(503, text=refresh)

    provider = _provider(fail)
    with pytest.raises(ProviderError) as exc:
        provider.refresh(refresh)
    assert not exc.value.permanent
    assert exc.value.__context__ is None
    assert refresh not in str(exc.value)
    assert provider.revoke(refresh) is False


def test_revoke_sends_only_token_in_form() -> None:
    refresh = token_urlsafe()

    def revoke(request: httpx.Request) -> httpx.Response:
        assert _form(request, "revoke") == {"token": [refresh]}
        return httpx.Response(200)

    assert _provider(revoke).revoke(refresh) is True
