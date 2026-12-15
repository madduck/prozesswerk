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
token, in a file readable only by its owner.

## Consequences

The engine must implement the device flow and the loopback exchange. The CLI
never sees identity provider tokens.

## History

- 2026-12-13: Accepted.
- 2026-12-15: For the local flow, require an HTTPS origin. On POSIX, lock the
  CLI state directory while refreshing. Atomically replace one mode 0600 token
  file per origin. This keeps simultaneous commands from reusing a spent token.
