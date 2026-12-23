# ADR-0104: The browser sends the OIDC callback URL

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/operations.md`, `docs/api.md`
- **Date:** 2026-12-23

## Context

The engine read the OIDC callback URL from
`PROZESSWERK_FEDERATION__PROVIDER__CALLBACK`. One value served one UI origin. A
developer who ran the UI on another port got a redirect to the wrong port, and a
single deployment could not serve two origins without a restart.

The identity provider already decides which redirect URIs it accepts. It sends
an authorisation code only to a URI registered with it, and it compares the
`redirect_uri` at the token exchange with the one used to start the flow. The
engine's PKCE verifier, state and nonce, kept in the browser's cookie and the
server's login attempt, stop a different browser from redeeming the code.

## Decision

The login request names the callback. `GET /api/v1/auth/login` takes a
`callback` query parameter with the absolute URL of the engine's
`/api/v1/auth/callback`. The UI sends it. The engine checks the value with the
same rules that applied to the configured callback: HTTPS, or HTTP on
`localhost` when the development flag is on, with no user information. It stores
the value with the login attempt and uses that stored value for the
authorisation request and for the token exchange.

The engine no longer has a configured callback.
`PROZESSWERK_FEDERATION__PROVIDER__CALLBACK` has no effect and is removed from
the documentation. The engine keeps no allowlist of callbacks. The identity
provider's registration list is the allowlist.

## Consequences

Each UI origin can run without an engine setting. Two UI ports work with one
engine. The engine trusts a query value that the identity provider then checks.
A rogue page can start a login, but the provider sends the code only to a
registered URI, and PKCE stops another browser from redeeming it. Registration
is therefore the only control over where a code goes, so each registered URI
must belong to a deployment the operator trusts.

The login attempt table gains a `redirect_uri` column (migration 0033). Attempts
expire after ten minutes, so the migration clears the table before it adds the
column.

## History

- 2026-12-23: Accepted.
