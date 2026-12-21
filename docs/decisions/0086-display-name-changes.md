# ADR-0086: Display name changes

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/user-stories.md`,
  `docs/operations.md`
- **Date:** 2026-12-21

## Context

A local account takes its display name from the username when it is created, and
nothing changes it afterwards. A holder or an administrator cannot correct the
name people see. Identity-provider accounts refresh their display name from
claims on every login (`auth/sessions.py`), so an edit to such an account would
be overwritten at the next login. Changes are therefore limited to accounts with
a local login.

## Decision

- `POST /api/v1/users/{user_id}/display-name` takes `display_name`. It needs
  `X-Prozesswerk-Request: 1` and an `Idempotency-Key`, and returns 204.
- An account holder may change their own name. An administrator may change any
  name. Anyone else gets 403.
- An account without a local login, such as an identity-provider account,
  returns 404.
- The name is trimmed first. It must then have 1 to 255 characters and must not
  contain control or format characters (Unicode categories Cc and Cf). A
  violation returns 422, and the stored value is the trimmed one.
- A name equal to the stored one returns 204 and records nothing. Any other
  change updates the account in one transaction and records `DisplayNameChanged`
  with the actor, the account, the old name and the new name.
- A retry with the same key is recognised by a command receipt. Its fingerprint
  is the account ID and the name. The same key and name return 204 without
  renaming again. The same key with another name returns 409
  `idempotency_conflict`.
- `GET /api/v1/users` gives each item a `local_login` boolean, next to the
  existing `is_active`, so the administration pages can offer the change only
  where it applies. Migration `0024` widens the event type constraint.

## Consequences

Old and new names are personal data, and they now sit in the append-only system
log. ADR-0024 keeps submitted values out of events. This decision accepts the
names in the log because the audit trail must show what changed, but it means a
later erasure request cannot remove them from the log. Revisit this with the
erasure work deferred in `docs/notes-to-future-self.md`.

Identity-provider accounts keep their claim-based names and cannot be renamed
here. An administrator who needs a different name for such a person must change
it at the provider.

## History

- 2026-12-21: Accepted.
- 2026-12-21: Tightened the name rule to refuse control and format characters
  (Cc and Cf) before release, replacing the NUL-only check of 835b09d.
