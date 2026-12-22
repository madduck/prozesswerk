# ADR-0078: Local password change

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/user-stories.md`,
  `docs/threat-model.md`
- **Date:** 2026-12-20

## Context

Local accounts have passwords that only an administrator can create, and nothing
changes them. A holder cannot move off a password they have shared, and an
administrator cannot recover an account. ADR-0067 asked for a review of the
creation retries before password changes were added. That review found the
creation path sound: it checks the administrator right on retry, verifies the
password against the Argon2 hash, fingerprints the account name only, and stores
no password material. The change follows the same rules.

## Decision

- `POST /api/v1/users/{user_id}/password` takes `password` (at least the
  configured minimum, 12 by default, to 4096 characters; ADR-0090) and, when the
  caller changes their own password, `current_password`. It needs
  `X-Prozesswerk-Request` and `Idempotency-Key`, and returns 204.
- A holder changes their own password with the current one. The check uses the
  same `LocalLogin` limits as login, so wrong attempts count against the same
  username and IP. A wrong password returns 403 `current_password_incorrect`; a
  limited account returns 429. The refusal is committed, so the failure counts.
- An administrator sets another account’s password without the current one. A
  non-administrator gets 403, and an account with no local password gets 404.
- In the same transaction the change stores the new Argon2 hash, ends the
  account’s other sessions and records `PasswordChanged`. The holder’s own
  session stays signed in. An administrator’s change ends all of the target’s
  sessions.
- A retry with the same key is recognised by a command receipt. The receipt’s
  fingerprint is the account ID. The retry returns 204 when the new password
  matches the stored hash, and it does not ask for the current password again. A
  different password under the key returns 409 `idempotency_conflict`. No
  password or digest is stored in the receipt.
- The route exists only when local login is enabled, as the login route does.
- The minimum for a password change is the configured `password_min_length`
  (ADR-0090). Bootstrap and account creation use the same setting.

## Consequences

A stolen access token can try the current password only within the login limits,
which also cover login. A holder who changes the password keeps the current
session, so the CLI or browser they use is not signed out. An administrator
resetting a password ends every session of that account, which is the stronger
response to a suspected compromise. Accounts created before this change can hold
passwords shorter than 12 characters until their holder changes them.

## History

- 2026-12-20: Accepted.
- 2026-12-22: The fixed minimum of 12 and the one-character creation minimum are
  superseded by the configurable `password_min_length` (ADR-0090).
