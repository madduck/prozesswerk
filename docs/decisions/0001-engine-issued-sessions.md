# ADR-0001: Engine-issued sessions

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Users authenticate through OIDC or, optionally, a local account. The API and WebSockets must accept one token format from one issuer, and revocation must have one mechanism.

## Decision

Every login, OIDC or local, ends with the engine issuing its own access token and a rotating refresh token. The API and WebSockets accept only engine tokens. Only refresh contacts the identity provider, and only for OIDC sessions.

## Consequences

One validation path and one revocation mechanism. Dual validation of IdP and engine tokens was rejected: it doubles the hot path and makes local revocation harder.

## History

- 2026-12-13: Accepted.
