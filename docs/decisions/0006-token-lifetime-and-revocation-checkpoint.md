# ADR-0006: Token lifetime and revocation checkpoint

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Access tokens that are checked for revocation on every request need a database lookup per request. Tokens that are never checked stay valid after revocation.

## Decision

Access tokens last 5 minutes. Revocation is checked at refresh, not on each request. So a revoked session stops working within 5 minutes. API and WebSocket requests validate signature, audience and expiry only.

## Consequences

Changing the 5-minute bound requires updating this ADR, `docs/auth.md` and `AGENTS.md` together.

## History

- 2026-12-13: Accepted.
