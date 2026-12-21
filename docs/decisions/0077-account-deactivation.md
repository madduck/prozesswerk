# ADR-0077: Account deactivation

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/user-stories.md`,
  `docs/operations.md`
- **Date:** 2026-12-20

## Context

`User.is_active` already gates refresh, login and assignment, but nothing sets
it to false. A leaver therefore keeps a working account until someone changes
the database. Deactivation must follow the safeguard for removing an
administrator’s local membership (ADR-0067), and it must not strand open work.

## Decision

- An administrator deactivates an account with
  `POST /api/v1/users/{user_id}/deactivate`, body `reason`, or
  `pwk users deactivate`. The response is `{"changed": true}` once, then
  `{"changed": false}` on repetition. The `Idempotency-Key` header is checked
  like other administration POSTs but no receipt is stored, because repetition
  is already harmless.
- In one transaction the change sets `is_active` to false, ends every open
  session of the account (one `SessionRevoked` event each) and records
  `UserDeactivated` with the actor and the reason.
- The change is refused with 409 `user_has_waiting_tasks` while the account
  holds a waiting task. The administrator reassigns those tasks first, with
  `POST /activations/{id}/reassignments`.
- The change is refused with 409 `last_active_administrator` when no other
  active administrator with an enabled login method would remain.
- Membership is kept. Assignment already skips inactive accounts.
- There is no reactivation in this decision. Deactivation is not deletion.

## Consequences

A deactivated user cannot refresh, so sessions end at once. Access tokens
already issued last until the 5-minute TTL, as recorded for revocation. An
administrator must reassign waiting work before deactivating someone, which
keeps steps from stalling silently. The account cannot be restored through the
API until a later decision adds reactivation. Repeated requests carry a key that
is never replayed, so a retry after a timeout returns `{"changed": false}`
rather than the original result.

## History

- 2026-12-20: Accepted.
- 2026-12-21: Extended by ADR-0085, which adds reactivation.
