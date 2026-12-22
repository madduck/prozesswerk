# ADR-0068: Opt-in HTTP OIDC callback for localhost

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/operations.md`
- **Date:** 2026-12-18

## Context

[RFC 9700 §2.6](https://www.rfc-editor.org/rfc/rfc9700.html#section-2.6)
reserves HTTP redirects for native apps on loopback. A local development server
benefits from testing browser login without setting up a TLS proxy.

## Decision

Require HTTPS by default. Allow an HTTP callback with host `localhost` only when
the development flag `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is on (ADR-0095).
Keep all other URL checks. The issuer and discovered endpoints still require
HTTPS. Keep the login and session cookie attributes unchanged. The development
launcher passes federation settings only to Uvicorn, not to migrations or
seeding. It keeps its own database, session and local login settings.

## Consequences

Use this setting only on a development server bound to the loopback interface.
The setting does not change the listener address. The identity provider must
allow the registered HTTP callback. The browser must permit `Secure` cookies on
HTTP `localhost`. If either rejects HTTP, use HTTPS.

## History

- 2026-12-22: The callback-only switch is replaced by the development flag, with
  no alias (ADR-0095).
- 2026-12-19: Pass federation settings through the development launcher.
- 2026-12-18: Accepted.
