# ADR-0067: Local account and group administration

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/api.md`
- **Date:** 2026-12-17

## Context

After bootstrap, administrators need to create accounts and groups and assign
work to people. Two administrators could each remove their own grant at the same
time and leave nobody in charge.

## Decision

Only active members of `Administrators` can list users and groups, create local
accounts and groups, or change local memberships. Check the database for each
operation. A new local account starts without groups. Never link it to a
provider identity by name or email.

Before changing a membership, take the same PostgreSQL table lock as bootstrap.
Check the caller’s rights after taking the lock. Refuse to remove a local grant
unless an active administrator with an identity for an enabled login method
would remain. Count both sources. Never change an OIDC grant.

Use command receipts for creation (ADR-0045). Fingerprint only the account or
group name. On a user retry, verify the supplied password against the account’s
Argon2 hash. Never store a password or fast password digest in a receipt.
Reviewed on 2026-12-20 before password changes; the rules hold for them too
(ADR-0078).

Record `LocalUserCreated`, `GroupCreated`, `MembershipAdded` or
`MembershipRemoved` in the same transaction as the change. Record the actor,
time and affected IDs. Repeating a membership request that changes nothing
produces no event.

## Consequences

Concurrent removals see the result of earlier commits. Membership changes can
delay provider sync until the transaction ends. The guard applies to local
removals. A provider can still withdraw its own grants during sync.

## History

- 2026-12-17: Accepted.
- 2026-12-20: Creation retries reviewed before password changes (ADR-0078). No
  change to the creation path was needed.
