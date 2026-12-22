# ADR-0076: Public sign-in methods

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/user-stories.md`
- **Date:** 2026-12-20

## Context

Werkbank decides which sign-in controls to show from build flags. Those flags
can drift from the server's configuration. The browser chooser already knows
which methods are enabled, but no route reports them before sign-in.

## Decision

- `GET /api/v1/auth/methods` is public and needs no token. It returns
  `{"oidc": bool, "local": bool, "password_min_length": int}`: whether OIDC is
  configured, whether local accounts are enabled, and the password minimum
  (ADR-0090).
- The response holds identifiers only. Labels belong to the interface and the
  bundle (ADR-0051).
- The route has no CLI command. The CLI picks its method through `login`, so the
  exemption is recorded in `tests/integration/test_cli_auth.py`.
- A configured but unreachable OIDC provider still reports `oidc: true`. This
  matches the chooser (US-AUTH-02), which keeps the local form available during
  an outage.

## Consequences

Werkbank can drop its build-flag dependency for the sign-in controls. The route
reveals which methods a deployment enables, which the chooser already shows
before sign-in. It adds no information about accounts.

## History

- 2026-12-20: Accepted.
- 2026-12-22: Added the public `password_min_length` field (ADR-0090).
