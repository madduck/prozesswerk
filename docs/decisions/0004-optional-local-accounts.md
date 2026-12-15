# ADR-0004: Optional local accounts

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Some deployments need login without an identity provider, but self-service
accounts and password reset add attack surface and support load we do not need.

## Decision

Local authentication is off by default and enabled per deployment. Accounts are
created only by the admin CLI. There is no self-registration and no self-service
or email password reset. Passwords use argon2id. Login is rate-limited per
username and per IP, and unknown users and wrong passwords get the same
response.

## Consequences

Disabling local auth returns 404 on the local endpoint and refuses existing
local sessions. Local users are kept, not deleted.

## History

- 2026-12-15: Register the local login route only when enabled. Disabled
  deployments return 404 before header and body validation.

- 2026-12-13: Accepted.
- 2026-12-15: Share fixed-window failure counters across workers in PostgreSQL.
  Deployments set both thresholds and the interval. Check IP before username to
  bound allocations from a blocked client. A successful login does not clear
  other failures.
