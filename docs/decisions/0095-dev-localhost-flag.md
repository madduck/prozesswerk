# ADR-0095: One development flag for localhost HTTP and loopback targets

- **Status:** Accepted
- **Specs:** `docs/operations.md`, `docs/auth.md`, `docs/threat-model.md`
- **Date:** 2026-12-22

## Context

A local UI, a local identity provider and a local webhook receiver each need a
plain HTTP or loopback exception. ADR-0068 added a variable for the OIDC
callback only, and ADR-0089 accepted listed `localhost` origins without any
switch. ADR-0023 and ADR-0093 refuse loopback webhook targets with no exception.
Three separate switches would make it hard to see what a development server
allows.

## Decision

One switch, `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST`, read by
`allow_http_localhost` in `prozesswerk.config.dev`. The variable enables the
switch only when it holds `1`, `true`, `yes` or `on`, in any case. Every other
value, including an empty one, leaves it off. No other value is an error.

When the switch is on, and only then, the engine allows:

- `http://localhost` origins, with or without a port, in `browser_origins` and
  `origin`, for the WebSocket check, CORS and the absolute `return_to` check.
  Each origin must still be listed. `127.0.0.1` stays refused (ADR-0089).
- An HTTP OIDC callback on host `localhost` (ADR-0068). The issuer and the
  discovered endpoints stay HTTPS.
- Webhook targets that resolve to loopback: `localhost`, `127.0.0.1` and `::1`.
  Deliveries still use HTTPS (ADR-0093).

Private, link-local and other non-public addresses stay refused. The CLI keeps
its HTTP rule for `localhost` (ADR-0011), because it is not one of the three
uses.

`PROZESSWERK_FEDERATION__PROVIDER__DEV_ALLOW_HTTP_LOCALHOST` is removed. It has
no alias and no fallback. Setting it now has no effect, so an HTTP callback is
refused until the new variable is set.

## Consequences

Development servers can run without TLS on loopback. Operators must set the
switch only on a development server with loopback listeners. Turning it off and
restarting the engine restores the strict rules.

The switch adds these risks, which the operations guide repeats:

- Any local process that serves a listed `localhost` port receives the user’s
  credentials for that origin.
- An administrator can point a webhook binding at a local service, such as a
  database or admin port. The payload is signed, but the target is not checked
  for what it is.

The switch is read from the environment when each check runs. A running engine
cannot change it except by restart.

## History

- 2026-12-22: Accepted. Replaces
  `PROZESSWERK_FEDERATION__PROVIDER__DEV_ALLOW_HTTP_LOCALHOST` (ADR-0068) and
  gates the localhost origins (ADR-0089). Adds loopback webhook targets
  (ADR-0023).
- 2026-12-29: `AuthConfig.origin` replaces `websocket_origins`. It is checked at
  startup too.
