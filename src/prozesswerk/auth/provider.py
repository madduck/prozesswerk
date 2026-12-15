"""Discover the configured provider and exchange browser authorisation codes."""

from dataclasses import dataclass

import httpx2
from authlib.integrations.httpx_client import OAuth2Client  # type: ignore[import-untyped]  # Authlib ships no py.typed.
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ..config.oidc import Endpoint, OIDCConfig, ProviderConfig
from .credentials import CredentialKeys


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

    def _client(self) -> OAuth2Client:
        return OAuth2Client(
            self.config.client_id,
            self.config.client_secret.get_secret_value(),
            redirect_uri=self.config.callback,
            scope=self.config.scope,
            code_challenge_method="S256",
            transport=self.transport,
            trust_env=False,
            follow_redirects=False,
        )

    def authorize(self, *, state: str, nonce: str, verifier: str) -> str:
        """Build the browser redirect with a SHA-256 PKCE challenge."""
        with self._client() as client:
            url, _ = client.create_authorization_url(
                self.metadata.authorization_endpoint,
                state=state,
                nonce=nonce,
                code_verifier=verifier,
            )
        return str(url)

    def exchange(self, code: str, verifier: str) -> LoginTokens:
        """Redeem a code with its original verifier over the back channel."""
        with self._client() as client:
            tokens = client.fetch_token(
                self.metadata.token_endpoint,
                grant_type="authorization_code",
                code=code,
                code_verifier=verifier,
            )
        return LoginTokens.model_validate(tokens)
