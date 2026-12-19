# ADR-0011: CLI authentication

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

The CLI must log in without handling identity provider tokens or storing
passwords.

## Decision

Device flow is preferred. The engine brokers it: the CLI calls the engine, and
the engine calls the identity provider. A loopback redirect is the fallback,
with Authentik configured to accept `http://127\.0\.0\.1:\d+/callback`. Local
accounts log in with a password prompt. The CLI stores only the engine refresh
token, in a file readable only by its owner. Require HTTPS for every CLI command
except when the user explicitly configures an HTTP origin with host `localhost`.
This lets the CLI use the development listener without a TLS proxy.

An engine ticket is a random 256-bit value. Keep only its digest. Encrypt the
provider device code with the deployment key, binding it to that digest, issuer
and client. Enforce the polling interval on the server under a row lock. On
`slow_down`, add five seconds to the current interval. Consume the grant on
success, expiry or terminal error. Never persist the ticket in the CLI.

## Consequences

The engine must implement the device flow and the loopback exchange. The CLI
never sees identity provider tokens. HTTP does not protect the password or
tokens in transit. Use it only with a trusted local development server and
disposable credentials.

## History

- 2026-12-19: Offer to open the device login page with `xdg-open` when standard
  input is a terminal, defaulting to yes.
- 2026-12-19: Show the failure cause behind the error message by default, at
  INFO. Add `--quiet` to reduce output to the message alone, and make
  `--verbose` log each request the CLI makes.
- 2026-12-19: Pass the provider's `verification_uri_complete` through the
  brokered device start and print it when present, so the user does not retype
  the code.
- 2026-12-19: Name each failure cause in one sentence and add `--verbose`
  request logging. The HTTP loggers stay at INFO so tokens never enter the log.
- 2026-12-19: Allow explicit HTTP `localhost` origins for CLI commands.
- 2026-12-15: Migration `0009` stores encrypted grants for the brokered device
  flow.

- 2026-12-13: Accepted.
- 2026-12-15: For the local flow, require an HTTPS origin. On POSIX, lock the
  CLI state directory while refreshing. Atomically replace one mode 0600 token
  file per origin. This keeps simultaneous commands from reusing a spent token.
