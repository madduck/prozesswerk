# ADR-0002: Identity keyed on issuer and subject

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Email can change and is not unique across providers. Linking accounts by email
lets one provider's user take over another's account.

## Decision

A user is identified by `(provider, subject)` in the `identity` table. For OIDC
the subject is the `sub` claim. Email and display name are attributes, refreshed
on login and refresh. Identities are never linked automatically.

## Consequences

Linking an OIDC identity to an existing local user is an explicit administrator
action, out of scope for now.

## History

- 2026-12-13: Accepted.
- 2026-12-15: Migration `0002` uses `(provider, subject)` as the primary key.
  Email remains optional and non-unique.
