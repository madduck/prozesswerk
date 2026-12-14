# ADR-0005: Seamless OIDC login

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Most users have only the identity provider. An intermediate login page adds friction for them, but some users need the full chooser.

## Decision

`GET /auth/login` redirects straight to the identity provider. `?all=1` shows the chooser with the enabled methods. The parameter changes what is shown and nothing else.

## Consequences

Any future query parameter that changes authentication behaviour requires a new ADR.

## History

- 2026-12-13: Accepted.
