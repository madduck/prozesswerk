# ADR-0085: Account reactivation

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/user-stories.md`,
  `docs/operations.md`, `docs/notes-to-future-self.md`
- **Date:** 2026-12-21

## Context

ADR-0077 deactivates accounts but leaves reactivation out. A person who returns,
or an account deactivated by mistake, can only be restored by a database change.
ADR-0077 deferred the decision on sessions and the audit trail. Login must still
never reactivate an account (ADR-0002); this decision adds an explicit
administrator action, which is not a login.

## Decision

- An administrator reactivates an account with
  `POST /api/v1/users/{user_id}/reactivate`, or `pwk users reactivate`. The
  request needs `X-Prozesswerk-Request: 1` and an `Idempotency-Key`. The
  response is 204. This reverses the statement in ADR-0077 that there is no
  reactivation.
- In one transaction the change sets `is_active` to true and records
  `UserReactivated` with the actor and the account, in the payload style of
  `UserDeactivated`.
- Reactivating an active account returns 204, changes nothing and records no
  event.
- Sessions that deactivation ended stay ended. The person signs in again to get
  a new session. Local and identity-provider sign-in both check `is_active`, so
  both work again.
- Only members of `Administrators` may reactivate. An unknown account
  returns 404.
- A retry with the same key is recognised by a command receipt whose fingerprint
  is the account ID. The retry returns 204 without repeating the change. The
  same key for a different account returns 409 `idempotency_conflict`.
- Migration `0023` widens the event type constraint to include
  `UserReactivated`. Its downgrade fails while such events exist, as migration
  `0017` does for deactivation.

## Consequences

An administrator can undo a mistaken deactivation without a database change, and
the system log shows who did it. The person must sign in again, which keeps the
session history honest. A replay within the retention period returns 204 even if
the account was deactivated again in the meantime; the replay does not
reactivate it, so the administrator sends a new key for a new change. The
rollback to `0022` is refused while reactivation events exist, because the
system log is append-only.

## History

- 2026-12-21: Accepted. Extends ADR-0077.
