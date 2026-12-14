# ADR-0034: One engine per organisation

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Organisations need isolation and simple backups. Row-level multi-tenancy adds complexity to every query and to the authorisation model, and the expected scale does not justify it.

## Decision

Each organisation runs its own deployment with its own database. There is no shared multi-tenant engine, and row-level tenancy is not designed.

## Consequences

Isolation and backups are simple. Operating many deployments is more work at scale. Revisit if the number of organisations grows.

## History

- 2026-12-13: Accepted.
