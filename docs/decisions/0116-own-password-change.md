# ADR-0116: Own password change and the local-password flag

- **Status:** Accepted
- **Specs:** `docs/api.md`
- **Date:** 2026-12-25

## Context

Local account holders can change their own password through
`POST /users/{id}/password` with `current_password` (ADR-0078). Werkbank users
had no way to reach it. The side panel needs to show a link, but only to
accounts that can use it. `CurrentUser` did not say whether an account holds a
local password, and the UI could only read the deployment's `local` flag from
`GET /auth/methods`. That flag cannot tell SSO-only accounts apart, so the link
would lead them to a 404.

## Decision

- `GET /auth/me` returns `has_local_password`. It is true when local login is
  enabled and the account has a local credential. The field is read-only and
  adds no new route.
- Werkbank shows its own-password page and side-panel link only when this flag
  is true.

## Consequences

The UI can decide per account without guessing from the deployment settings.
The `CurrentUser` contract gains one field, which is additive for existing
clients. Werkbank's contract snapshot changes with it. The flag reveals only
whether a password exists, not any password material, and the engine still
checks the current password on every change.

## History

- 2026-12-25: Accepted.
