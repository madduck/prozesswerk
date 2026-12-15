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

Serialise concurrent first logins for the same provider and subject. Create one
user and allow separate sessions. Use the subject as the display name if the
provider omits the name. Never reactivate an inactive account on login.

## Consequences

Linking an OIDC identity to an existing local user is an explicit administrator
action, out of scope for now.

## History

- 2026-12-15: Reject NUL and unpaired Unicode surrogates in stored identity,
  membership and audit text before passing those values to PostgreSQL.

- 2026-12-13: Accepted.
- 2026-12-15: Specify concurrent first login and missing profile attributes.
- 2026-12-15: Migration `0002` uses `(provider, subject)` as the primary key.
  Email remains optional and non-unique.
