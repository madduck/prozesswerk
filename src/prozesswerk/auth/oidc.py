"""Verify provider ID tokens only during a provider exchange."""

from dataclasses import dataclass
from datetime import datetime

import jwt


@dataclass(frozen=True)
class IDTokens:
    """Use only the configured issuer’s public keys, never a URL from a token."""

    issuer: str
    client_id: str
    keys: jwt.PyJWKClient

    def login(self, token: str, *, nonce: str, at: datetime) -> dict[str, object]:
        """Bind the ID token to this browser’s authorisation request."""
        claims = self._verify(token, at)
        if claims.get("nonce") != nonce:
            raise jwt.InvalidTokenError("oidc_nonce_mismatch")
        return claims

    def device(self, token: str, *, at: datetime) -> dict[str, object]:
        """Verify a token received directly in the back-channel device grant."""
        return self._verify(token, at)

    def refresh(self, token: str, *, subject: str, at: datetime) -> dict[str, object]:
        """Reject attempts to switch identities within a session."""
        claims = self._verify(token, at)
        if claims["sub"] != subject:
            raise jwt.InvalidTokenError("oidc_subject_mismatch")
        return claims

    def _verify(self, token: str, at: datetime) -> dict[str, object]:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
            raise jwt.InvalidTokenError("oidc_header_invalid")
        key = self.keys.get_signing_key(kid)
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=self.issuer,
            audience=self.client_id,
            options={
                "require": ["iss", "aud", "sub", "exp", "iat"],
                "strict_aud": True,
                "verify_iat": False,
                "verify_exp": False,
                "verify_nbf": False,
            },
        )
        now = at.timestamp()
        if (
            not claims["sub"]
            or claims.get("azp", self.client_id) != self.client_id
            or type(claims["iat"]) is not int
            or type(claims["exp"]) is not int
            or type(claims.get("nbf", 0)) is not int
            or not claims["iat"] <= now < claims["exp"]
            or claims.get("nbf", 0) > now
        ):
            raise jwt.InvalidTokenError("oidc_claims_invalid")
        return claims
