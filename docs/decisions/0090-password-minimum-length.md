# ADR-0090: Configurable password minimum length

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/api.md`, `docs/operations.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-22

## Context

Two rules disagreed. ADR-0078 required 12 characters for a password change.
Account creation and bootstrap accepted one character or more, because ADR-0078
left them unchanged. A password is equally weak whichever path set it, and the
deployment, not the code, should choose how strict to be. The notes file already
asked for this decision.

## Decision

- `password_min_length` in the authentication configuration sets the minimum for
  every local password. Its environment variable is
  `PROZESSWERK_LOCALAUTH_PASSWORD_MIN_LENGTH`. The default is 12, the stricter
  of the two earlier values. The value must be from 1 to 4096. The server
  refuses to start with any other value.
- The same value applies to account creation, to a holder's own change, to an
  administrator's set, and to `pwk admin bootstrap`. A shorter password is
  refused with 422, or with exit code 2 for bootstrap.
- The maximum stays at 4096 characters. No other policy rule is added.
- Login does not check length. Changing the setting never invalidates a stored
  password. The minimum applies to new passwords only.
- The CLI has no minimum of its own, because it does not read the server's
  configuration. It sends the password, and the server refuses a short one. The
  CLI then reports the HTTP 422. Bootstrap runs on the server host and reads the
  same variable there.
- ADR-0078's fixed minimum of 12 for password changes and its statement that
  creation accepts one character are superseded by this setting.

## Consequences

Operators choose the strictness of their deployment, and the default is the
stricter earlier value. Accounts created before a raised minimum keep their
passwords until their holders change them. The server does not force a change.

The CLI reports a short password only as a generic HTTP 422 message. Showing the
rule would need the CLI to learn the minimum from the server, which is a
separate change. Bootstrap must see the same value as the server, so an operator
must set the variable on the host that runs it. A retry with the same
idempotency key is checked against the current minimum before the stored
receipt. After a raise, a retry with a shorter password gets 422, not the
original 204.

The domain functions `create_local_user`, `change_password` and `bootstrap` do
not check length. The API and the bootstrap command do.

## History

- 2026-12-22: Accepted.
- 2026-12-22: `GET /api/v1/auth/methods` publishes the value as the integer
  `password_min_length`, so a browser can give feedback before sign-in
  (ADR-0076).
