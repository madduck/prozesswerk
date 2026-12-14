# ADR-0008: No admin endpoint for session revocation yet

- **Status:** Superseded by ADR-0046. Was: Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Administrators may need to end a user's sessions. An endpoint would add an API surface and its own tests, and no current need requires it.

## Decision

Revocation is a direct database update until an endpoint is specified.

## Consequences

`AGENTS.md` forbids adding the endpoint without updating `docs/auth.md`.

## History

- 2026-12-13: Accepted.
- 2026-12-13: Under review. The API draft lists a revocation endpoint, which conflicts with this record. See api.md, open conflicts.
- 2026-12-13: Superseded by ADR-0046. The endpoint is added, with the reason recorded in the system log.
