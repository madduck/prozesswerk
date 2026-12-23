"""Discover the configured provider and exchange browser authorisation codes."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property

import httpx2
import jwt
from authlib.integrations.httpx_client import OAuth2Client  # type: ignore[import-untyped]  # Authlib ships no py.typed.
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ..config.oidc import Endpoint, OIDCConfig, ProviderConfig
from .credentials import CredentialKeys
from .oidc import IDTokens


class Federation(BaseModel):
    """Enable OIDC only with client settings and credential encryption keys."""

    provider: ProviderConfig
    keys: CredentialKeys
    groups: OIDCConfig = Field(default_factory=OIDCConfig)


class Metadata(BaseModel):
    """Trusted endpoints from an issuer-matched discovery document."""

    issuer: str
    authorization_endpoint: Endpoint
    token_endpoint: Endpoint
    jwks_uri: Endpoint
    userinfo_endpoint: Endpoint | None = None
    device_authorization_endpoint: Endpoint | None = None


class DeviceAuthorization(BaseModel):
    """Private provider reply, never serialised to the command line."""

    model_config = ConfigDict(hide_input_in_errors=True)
    device_code: SecretStr = Field(min_length=1)
    user_code: str = Field(pattern=r"^[ -~]+$", max_length=128)
    verification_uri: Endpoint
    verification_uri_complete: Endpoint | None = None
    interval: int = Field(default=5, gt=0, le=86400)
    expires_in: int = Field(gt=0, le=86400)


class LoginTokens(BaseModel):
    """Require both a signed assertion and a renewable provider credential."""

    model_config = ConfigDict(hide_input_in_errors=True)
    id_token: SecretStr = Field(min_length=1)
    refresh_token: SecretStr = Field(min_length=1)


@dataclass(frozen=True)
class Provider:
    """Share immutable configuration, never a client’s cookies or token state."""

    config: ProviderConfig
    metadata: Metadata
    transport: httpx2.BaseTransport | None = None

    @classmethod
    def discover(
        cls, config: ProviderConfig, *, transport: httpx2.BaseTransport | None = None
    ) -> "Provider":
        """Resolve endpoints only from the configured issuer, without redirects."""
        url = config.issuer.rstrip("/") + "/.well-known/openid-configuration"
        with httpx2.Client(transport=transport, trust_env=False) as client:
            response = client.get(url)
            response.raise_for_status()
            metadata = Metadata.model_validate_json(response.content)
        if metadata.issuer != config.issuer:
            raise ValueError("oidc_issuer_mismatch")
        return cls(config, metadata, transport)

    def _client(self, redirect_uri: str | None = None) -> OAuth2Client:
        return OAuth2Client(
            self.config.client_id,
            self.config.client_secret.get_secret_value(),
            redirect_uri=redirect_uri,
            scope=self.config.scope,
            code_challenge_method="S256",
            transport=self.transport,
            trust_env=False,
            follow_redirects=False,
        )

    def authorize(
        self, *, state: str, nonce: str, verifier: str, redirect_uri: str
    ) -> str:
        """Build the browser redirect with a SHA-256 PKCE challenge."""
        with self._client(redirect_uri) as client:
            url, _ = client.create_authorization_url(
                self.metadata.authorization_endpoint,
                state=state,
                nonce=nonce,
                code_verifier=verifier,
            )
        return str(url)

    def start_device(self) -> DeviceAuthorization | None:
        """Request a device code from a provider advertising device support."""
        endpoint = self.metadata.device_authorization_endpoint
        if endpoint is None:
            return None
        with httpx2.Client(transport=self.transport, trust_env=False) as client:
            response = client.post(
                endpoint,
                auth=(
                    self.config.client_id,
                    self.config.client_secret.get_secret_value(),
                ),
                data={"scope": self.config.scope},
            )
            response.raise_for_status()
            return DeviceAuthorization.model_validate_json(response.content)

    def poll_device(self, code: str) -> LoginTokens:
        """Redeem the private device code without a redirect URI."""
        with OAuth2Client(
            self.config.client_id,
            self.config.client_secret.get_secret_value(),
            transport=self.transport,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            tokens = client.fetch_token(
                self.metadata.token_endpoint,
                grant_type="urn:ietf:params:oauth:grant-type:device_code",
                device_code=code,
            )
        return LoginTokens.model_validate(tokens)

    def exchange(self, code: str, verifier: str, redirect_uri: str) -> LoginTokens:
        """Redeem a code with its original verifier and redirect URI."""
        with self._client(redirect_uri) as client:
            tokens = client.fetch_token(
                self.metadata.token_endpoint,
                grant_type="authorization_code",
                code=code,
                code_verifier=verifier,
            )
        return LoginTokens.model_validate(tokens)

    def renew(
        self,
        token: str,
        subject: str,
        ids: IDTokens,
        *,
        clock: Callable[[], datetime],
    ) -> tuple[dict[str, object], str]:
        """Use a signed ID token when present, otherwise query userinfo once."""
        with self._client() as client:
            tokens = client.refresh_token(
                self.metadata.token_endpoint, refresh_token=token
            )
        if "id_token" in tokens:
            # Read the clock after the exchange: the IdP stamps iat during it.
            claims = ids.refresh(tokens["id_token"], subject=subject, at=clock())
        else:
            if self.metadata.userinfo_endpoint is None:
                raise ValueError("missing_userinfo_endpoint")
            with httpx2.Client(transport=self.transport, trust_env=False) as http:
                response = http.get(
                    self.metadata.userinfo_endpoint,
                    headers={"Authorization": "Bearer " + tokens["access_token"]},
                )
                response.raise_for_status()
                claims = response.json()
            if (
                not isinstance(claims, dict)
                or claims.get("sub") != subject
                or claims.get("iss", self.config.issuer) != self.config.issuer
            ):
                raise ValueError("invalid_userinfo_identity")
            claims["iss"] = self.config.issuer
        # Authlib retains the submitted refresh token when the IdP omits it.
        replacement = tokens["refresh_token"]
        if not isinstance(replacement, str) or not replacement:
            raise ValueError("invalid_provider_refresh_token")
        return claims, replacement


@dataclass(frozen=True)
class FederatedLogin:
    """Share discovery and verification keys between browser login and refresh."""

    config: Federation
    transport: httpx2.BaseTransport | None = None

    @cached_property
    def provider(self) -> Provider:
        """Discover on demand so the local login works during an outage."""
        return Provider.discover(self.config.provider, transport=self.transport)

    @cached_property
    def ids(self) -> IDTokens:
        """Cache issuer keys independently of the engine token verifier."""
        settings = self.config.provider
        return IDTokens(
            settings.issuer,
            settings.client_id,
            jwt.PyJWKClient(self.provider.metadata.jwks_uri, timeout=5),
        )
