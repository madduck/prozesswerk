# ADR-0064: Sibling-origin browser clients with credentialed CORS

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/api.md`, `docs/threat-model.md`,
  `docs/operations.md`
- **Date:** 2026-12-16

## Context

A client at `https://ui.example.org` calls the engine at
`https://api.example.org`. These origins differ, but both belong to the same
site. The browser sends the engine’s `SameSite=Lax` cookies to the engine when
the client includes credentials. The client never needs the cookie values.

## Decision

- Keep the `__Host-` cookies from ADR-0019. Never set `Domain`. Sharing cookies
  with the parent domain would let other hosts receive or overwrite them.
- `AuthConfig.browser_origins` lists trusted HTTPS origins. Compare the exact
  origin, including any non-default port. Operators must choose sibling hosts on
  the same site. The empty default grants no cross-origin access.
- On `/api/v1/` routes, allow credentialed cross-origin resource sharing (CORS)
  for listed origins only. Return the matching `Access-Control-Allow-Origin`,
  `Access-Control-Allow-Credentials: true` and `Vary: Origin`. Answer preflights
  before authentication. Allow `GET`, `POST`, `PUT`, `PATCH`, `DELETE`,
  `Content-Type`, `Idempotency-Key`, `X-Prozesswerk-Request`,
  `X-Prozesswerk-Session` and `Authorization`. Keep the custom header check on
  POST, PUT, PATCH and DELETE.
- Extend ADR-0005: `return_to` can also be an absolute URL on a listed origin.
  Apply the same path checks as for a local target.
- Allow these origins on cookie-authenticated WebSockets too. The engine's own
  `origin` grants socket access only.

## Consequences

A compromised listed client can read responses and act as the signed-in user.
Remove its origin before retiring or transferring the host. A site outside the
list cannot pass the preflight for the required request header.

## History

- 2026-12-25: Allow `PATCH`, with the same header check (ADR-0119).
- 2026-12-22: Accept listed `http://localhost` origins (ADR-0089).
- 2026-12-17: Include membership changes (ADR-0067).

- 2026-12-16: Proposed.
- 2026-12-17: Accepted with host-only cookies and explicit browser origins.
- 2026-12-29: `AuthConfig.origin` replaces `websocket_origins`. It is checked at
  startup too.
