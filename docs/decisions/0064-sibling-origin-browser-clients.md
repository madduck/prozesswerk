# ADR-0064: Sibling-origin browser clients with credentialed CORS

- **Status:** Proposed
- **Specs:** `docs/auth.md`, `docs/api.md`, `docs/threat-model.md`, `docs/operations.md`
- **Date:** 2026-12-16

## Context

A browser client may be hosted on a sibling host, for example `ui.example.org`,
with the engine at `api.example.org`. Both must share a registrable domain,
such as `example.org`. Browsers then treat them as one site, so `SameSite=Lax`
cookies are still sent on credentialed cross-origin requests.

Today the browser session depends on same-origin rules. The access and refresh
cookies are `__Host-` cookies, which the browser sends only to the host that set
them. `return_to` accepts only a path on the engine's origin. The API sends no
CORS headers.

## Decision

For a sibling deployment, the engine serves a configured allow-list of browser
origins. Same-origin deployments are unchanged.

1. **Origin allow-list.** Configuration lists exact `https` origins. Matching is
   an exact string comparison, with no wildcards, suffix matches or `null`. The
   same list governs CORS, the WebSocket `Origin` check (ADR-0019, `docs/auth.md`)
   and `return_to` targets.
2. **Session cookies.** The access and refresh cookies drop the `__Host-` prefix
   and set `Domain` to the registrable domain from configuration. Both are
   `Secure`, `HttpOnly` and `SameSite=Lax`. The access cookie has
   `Path=/api/v1`. The refresh cookie has `Path=/api/v1/auth/refresh`. The
   engine reads them only on those paths. Proposed names are `pw-access` and
   `pw-refresh`, so an old host-only cookie is never read as a sibling-scoped
   one. The login-attempt cookie `__Host-pw-login` does not change.
3. **CORS on `/api/v1`.** For an allow-listed `Origin`, the response carries that
   exact origin, `Access-Control-Allow-Credentials: true` and `Vary: Origin`.
   Preflights are answered without authentication. Allowed methods are `GET` and
   `POST`. Allowed headers are `Content-Type`, `Idempotency-Key`,
   `X-Prozesswerk-Request`, `X-Prozesswerk-Session` and `Authorization`. Any other
   origin gets no CORS headers.
4. **`return_to`.** An absolute `https` URL is accepted when its origin is on the
   allow-list and its path meets the existing checks. Otherwise only a same-origin
   path is accepted, as now.
5. **Startup check.** The engine refuses to start with a sibling configuration
   whose cookie domain is not a parent of every allow-listed origin.

## Consequences

- A browser client can be hosted on any sibling host under the same registrable
  domain, with no change to routes or schemas.
- The custom request headers are non-simple, so each cross-origin state change
  needs a preflight. An origin off the list fails it, which keeps
  `X-Prozesswerk-Request` an effective CSRF control.
- **New exposure.** A cookie set on the parent domain is sent to every host under
  it, and any such host can set or overwrite a cookie of the same name. The
  engine cannot prevent this for `Domain`-scoped cookies. See T-34 and T-35. The
  decision accepts this cost explicitly.
- Same-origin deployments keep `__Host-` cookies and the current `return_to`
  rule.
- The WebSocket rule applies unchanged, because the same cookies and origin
  list apply.
- A guest flow that exchanges a credential cross-origin must pass the same CORS
  rules.

## History

- 2026-12-16: Proposed. On acceptance, this supersedes in part ADR-0019 (cookie
  and origin rules) and ADR-0005 (`return_to`) for sibling deployments only. Their
  records are updated then, not now.
