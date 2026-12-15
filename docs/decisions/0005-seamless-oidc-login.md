# ADR-0005: Seamless OIDC login

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Most users have only the identity provider. An intermediate login page adds
friction for them, but some users need the full chooser.

## Decision

`GET /auth/login` redirects straight to the identity provider. `?all=1` shows
the chooser with the enabled methods. The parameter changes what is shown and
nothing else.

Discover endpoints from the configured HTTPS issuer. Require an exact issuer
match and HTTPS endpoints. Use a fixed callback URL and a confidential client
with HTTP Basic authentication at the token endpoint. Authlib sends the S256
PKCE challenge and redeems the code with the original verifier. Require both an
ID token and a provider refresh token before starting a session.

## Consequences

Any future query parameter that changes authentication behaviour requires a new
ADR.

## History

- 2026-12-13: Accepted.
- 2026-12-15: Specify discovery, client authentication and the code exchange.
