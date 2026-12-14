# ADR-0009: Administrators group and bootstrap

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Admin rights need a definition, and the first administrator cannot log in until one exists.

## Decision

Admin rights come from membership of the `Administrators` group, seeded by migration. The name is fixed in code. `prozesswerk admin bootstrap` creates the first local administrator directly in the database. It refuses to run when an administrator exists, and it is the only command that bypasses the API.

## Consequences

An identity provider group must be named `Administrators` to grant admin rights through OIDC.

## History

- 2026-12-13: Accepted.
