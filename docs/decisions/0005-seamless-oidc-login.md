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

Keep the verifier in a secure, host-only, HTTP-only browser cookie for ten
minutes. Store only a digest binding it to state, issuer and client ID, plus the
nonce, validated destination (ADR-0064) and expiry. Consume the matching request
in its own transaction before contacting the provider. This prevents a second
exchange even if the first fails. Discover the provider on demand so the local
chooser remains available during an outage.

## Consequences

Any future query parameter that changes authentication behaviour requires a new
ADR.

## History

- 2026-12-18: Allow an explicit HTTP callback for local development (ADR-0068).

- 2026-12-17: Allow configured HTTPS browser destinations (ADR-0064).

- 2026-12-15: Validate explicit ports on all provider URLs without normalising
  the issuer used for exact comparison.

- 2026-12-15: Migration `0008` adds one-use browser login attempts.

- 2026-12-13: Accepted.
- 2026-12-15: Specify discovery, client authentication and the code exchange.
