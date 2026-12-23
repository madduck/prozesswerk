"""Exercise discovery and PKCE without contacting an identity provider."""

from base64 import urlsafe_b64encode
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from pydantic import SecretStr, ValidationError

from prozesswerk.auth.provider import Provider
from prozesswerk.config.dev import ALLOW_HTTP_LOCALHOST
from prozesswerk.config.oidc import ProviderConfig, checked_callback

ISSUER = "https://id.example.org/tenant"
CALLBACK = "https://example.org/api/v1/auth/callback"
LOCAL_CALLBACK = "http://localhost:8001/api/v1/auth/callback"
CONFIG = ProviderConfig(
    issuer=ISSUER,
    client_id="client",
    client_secret=SecretStr("test-only"),
)
METADATA = {
    "issuer": ISSUER,
    "authorization_endpoint": ISSUER + "/authorize",
    "token_endpoint": ISSUER + "/token",
    "jwks_uri": ISSUER + "/keys",
    "userinfo_endpoint": ISSUER + "/userinfo",
}


@pytest.mark.parametrize("port", [1, 443, 65535])
def test_explicit_ports_preserve_issuer(port: int) -> None:
    issuer = f"https://example.org:{port}/tenant"
    assert (
        ProviderConfig.model_validate({**CONFIG.model_dump(), "issuer": issuer}).issuer
        == issuer
    )


@pytest.mark.parametrize("callback", [CALLBACK, LOCAL_CALLBACK])
def test_discover_and_exchange(monkeypatch: pytest.MonkeyPatch, callback: str) -> None:
    if callback == LOCAL_CALLBACK:
        monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            assert str(request.url) == ISSUER + "/.well-known/openid-configuration"
            assert "authorization" not in request.headers
            return httpx2.Response(200, json=METADATA)
        assert str(request.url) == METADATA["token_endpoint"]
        assert request.headers["authorization"].startswith("Basic ")
        assert parse_qs(request.content.decode()) == {
            "grant_type": ["authorization_code"],
            "code": ["one-time"],
            "code_verifier": [verifier],
            "redirect_uri": [callback],
        }
        return httpx2.Response(
            200,
            json={
                "access_token": "provider-access",
                "token_type": "Bearer",
                "id_token": "signed",
                "refresh_token": "provider-refresh",
            },
        )

    provider = Provider.discover(CONFIG, transport=httpx2.MockTransport(respond))
    verifier = "v" * 64
    url = provider.authorize(
        state="state", nonce="nonce", verifier=verifier, redirect_uri=callback
    )
    assert url.startswith(METADATA["authorization_endpoint"] + "?")
    query = parse_qs(urlsplit(url).query)
    assert query["state"] == ["state"] and query["nonce"] == ["nonce"]
    assert query["client_id"] == ["client"] and query["response_type"] == ["code"]
    assert query["redirect_uri"] == [callback]
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"] == [
        urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
    ]
    assert "openid" in query["scope"][0].split()
    assert verifier not in url and "test-only" not in url
    tokens = provider.exchange("one-time", verifier, callback)
    assert tokens.id_token.get_secret_value() == "signed"
    assert tokens.refresh_token.get_secret_value() == "provider-refresh"
    assert "provider-refresh" not in repr(tokens)


@pytest.mark.story("US-AUTH-01")
@pytest.mark.parametrize(
    ("flag", "accepted"),
    [
        ({}, False),
        ({ALLOW_HTTP_LOCALHOST: "false"}, False),
        ({ALLOW_HTTP_LOCALHOST: "enabled"}, False),
        ({"PROZESSWERK_FEDERATION__PROVIDER__DEV_ALLOW_HTTP_LOCALHOST": "true"}, False),
        ({ALLOW_HTTP_LOCALHOST: "true"}, True),
    ],
)
def test_dev_callback_follows_the_flag(
    monkeypatch: pytest.MonkeyPatch, flag: dict[str, str], accepted: bool
) -> None:
    for name, value in flag.items():
        monkeypatch.setenv(name, value)
    if accepted:
        assert checked_callback(LOCAL_CALLBACK) == LOCAL_CALLBACK
    else:
        with pytest.raises(ValueError, match="invalid_oidc_url"):
            checked_callback(LOCAL_CALLBACK)


@pytest.mark.parametrize(
    "callback",
    [
        "http://example.org/api/v1/auth/callback",
        "http://localhost.example.org/api/v1/auth/callback",
        "http://localhost./api/v1/auth/callback",
        "http://127.0.0.1/api/v1/auth/callback",
        "http://user@localhost/api/v1/auth/callback",
        "http://localhost:65536/api/v1/auth/callback",
        "http://localhost/api/v1/auth/callback#fragment",
    ],
)
def test_dev_callback_still_rejects_invalid_urls(
    monkeypatch: pytest.MonkeyPatch, callback: str
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    with pytest.raises(ValueError):
        checked_callback(callback)


def test_dev_callback_does_not_allow_http_issuer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ALLOW_HTTP_LOCALHOST, "1")
    with pytest.raises(ValidationError, match="issuer"):
        ProviderConfig.model_validate({**CONFIG.model_dump(), "issuer": LOCAL_CALLBACK})


@pytest.mark.parametrize(
    "bad",
    [
        "http://example.org",
        "https://user@example.org",
        "https://example.org:bad",
        "https://example.org:",
        "https://example.org/path\x7f",
        "https://example.org:0",
        "https://example.org:65536",
        "https://example.org:\x7f",
        "https://example.org#fragment",
        "https://example.org?x=y",
        "https://",
        "https://example.org\\other",
    ],
)
def test_reject_invalid_issuer(bad: str) -> None:
    with pytest.raises(ValidationError):
        ProviderConfig.model_validate({**CONFIG.model_dump(), "issuer": bad})


@pytest.mark.parametrize(
    "changes",
    [
        {"issuer": ISSUER + "/"},
        {"token_endpoint": "https://example.org:invalid/token"},
        {"device_authorization_endpoint": "https://example.org:65536/device"},
        {"token_endpoint": "http://example.org/token"},
        {"jwks_uri": "file:///keys"},
        {"authorization_endpoint": None},
    ],
)
def test_reject_invalid_metadata(changes: dict[str, object]) -> None:
    transport = httpx2.MockTransport(
        lambda request: httpx2.Response(200, json={**METADATA, **changes})
    )
    with pytest.raises(ValueError):
        Provider.discover(CONFIG, transport=transport)
