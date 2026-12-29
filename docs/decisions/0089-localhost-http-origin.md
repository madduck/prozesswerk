# ADR-0089: Accept listed HTTP origins on localhost

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/api.md`, `docs/operations.md`,
  `docs/threat-model.md`
- **Date:** 2026-12-22

## Context

A browser UI served from `http://localhost` cannot open the engine’s
cookie-authenticated WebSocket. The origin check and the browser origin
validator accept only `https://` origins (ADR-0064). A local UI also needs
credentialed CORS and login return targets. ADR-0068 and ADR-0011 already accept
HTTP on `localhost` for the OIDC callback and the CLI.

## Decision

- Trust an HTTP origin only when it is `http://localhost`, with or without a
  port, and that exact origin is listed in `AuthConfig.browser_origins` or is
  `AuthConfig.origin`. These settings stay the only source of trust. Do not add
  localhost to the defaults.
- Accept such entries in `browser_origins`. Keep rejecting every other `http://`
  origin, including `127.0.0.1`, `localhost.` and subdomains of `localhost`.
- Use one helper, `trusted_origin`, for the WebSocket check, the CORS allow-list
  on `/api/v1/` and the absolute `return_to` check. The helper enforces the HTTP
  rule at runtime, so an entry that bypasses validation, still cannot grant HTTP
  access to another host.
- Keep every other rule unchanged. HTTPS origins still match exactly. Query
  strings and a missing `Origin` still refuse the upgrade. Cookie attributes
  stay the same, including `Secure`, the `__Host-` prefix and `SameSite=Lax`.

## Consequences

A local UI can reach the engine without TLS on loopback. The operator must list
the exact origin, including its port. The engine’s traffic and cookies on
loopback are not encrypted.

Any process on the same machine that serves a listed port receives the user’s
credentials for that origin. It can read API responses, open
cookie-authenticated sockets and receive login redirects. Ports do not isolate
cookies: a page on another local port can overwrite the engine’s cookies, though
not read them, because they are `HttpOnly`. This risk exists for any HTTP
`localhost` setup (ADR-0068), but this decision adds the credentialed API
access.

Use a localhost origin only for development with a loopback listener. Never list
one on a deployed server. Removing the entry and restarting the engine revokes
access, because the configuration is read at startup. HTTP origins on any other
host stay refused.

## History

- 2026-12-22: Accepted.
- 2026-12-22: The flag now gates localhost origins. They are accepted only when
  `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is on (ADR-0095).
- 2026-12-29: `AuthConfig.origin` replaces `websocket_origins`. It is checked at
  startup too.
