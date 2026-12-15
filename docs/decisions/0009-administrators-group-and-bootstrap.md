# ADR-0009: Administrators group and bootstrap

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Admin rights need a definition, and the first administrator cannot log in until
one exists.

## Decision

Admin rights come from membership of the `Administrators` group, seeded by
migration. The name is fixed in code. `prozesswerk admin bootstrap` creates the
first local administrator directly in the database. It refuses to run when an
administrator exists, and it is the only command that bypasses the API.

Bootstrap locks membership writes before checking for any administrator. It
never attaches privileges to an existing local username. The account and its
`AdminBootstrapped` record share one transaction. The database login identifies
the operator because no engine identity exists for this action (ADR-0043).

## Consequences

An identity provider group must be named `Administrators` to grant admin rights
through OIDC.

## History

- 2026-12-13: Accepted.
- 2026-12-15: Verified concurrent attempts and rollback on audit failure. Use
  the database login as the bootstrap actor.
