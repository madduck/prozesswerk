# ADR-0006: Token lifetime and revocation checkpoint

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Access tokens that are checked for revocation on every request need a database
lookup per request. Tokens that are never checked stay valid after revocation.

## Decision

Local and OIDC sessions default to one week from login. A deployment can set a
different positive lifetime. Refresh does not extend it.

Access tokens last 5 minutes. Revocation is checked at refresh, not on each
request. So a revoked session stops working within 5 minutes. API and WebSocket
requests validate signature, audience and expiry only.

Reject WebSocket upgrades before acceptance if the token fails verification or
the request contains a query string. For cookie upgrades, require exactly one
HTTPS origin on the configured allowlist. End the handler and close the socket
with code `4401` at access token expiry.

## Consequences

A stolen refresh token works until the session expires, it is revoked or the
owner's next refresh reveals the reuse. A week gives a thief more time than a
day. An OIDC session still ends when the provider refuses a refresh.

Changing the 5-minute bound requires updating this ADR, `docs/auth.md` and
`AGENTS.md` together.

## History

- 2026-12-29: Default to one week instead of 24 hours, so people sign in less
  often.
- 2026-12-19: Log each refresh refusal and revocation at INFO with the session
  id, so an operator can see why a session ended.
- 2026-12-19: Default to 24-hour sessions to match the development launcher.
- 2026-12-13: Accepted.
- 2026-12-15: Define WebSocket upgrade checks and the expiry close code.
