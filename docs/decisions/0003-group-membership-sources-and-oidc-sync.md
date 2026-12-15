# ADR-0003: Group membership sources and OIDC sync

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Groups come from the identity provider, but local administrators may also need
to assign groups. A sync that replaces everything would erase local assignments.

## Decision

Membership rows carry a `source` of `oidc` or `local`. OIDC sync runs on login
and on every refresh, and replaces only the `oidc` rows. Unknown group names are
ignored. `autocreate_groups` defaults to off in every environment, including
development. Only an explicit deployment setting enables it. A missing claim
removes provider grants. A malformed claim rejects the sync before any writes.

## Consequences

Effective groups are the union of both sources. Authorisation reads the
database, never token claims.

## History

- 2026-12-13: Accepted.
- 2026-12-15: Serialise replacements per user. Reject malformed claims rather
  than treating them as group names. Keep an explicit opt-in for group creation.
