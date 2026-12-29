# ADR-0136: Names of environment variables

- **Status:** Accepted
- **Specs:** `docs/operations.md`, `docs/repository-setup.md`
- **Date:** 2026-12-28

## Context

The variables had two prefixes, `PWK_` and `PROZESSWERK_`. The passwords of the
database logins did not say that they belong to the database. The single sign-on
variables repeated the nesting of the engine's settings models, as in
`PROZESSWERK_FEDERATION__PROVIDER__CLIENT_ID`, which tells an operator nothing.

## Decision

- Each database password is `PROZESSWERK_DB_ROLE_PASSWORD`, where `ROLE` is
  `ADMIN` (the superuser), `MIGRATOR`, `RUNTIME` or `READER`. The accounts that
  the development script creates use `PROZESSWERK_DB_SEED_PASSWORD`.
- The other database settings of the Compose files are `PROZESSWERK_DB_NAME`,
  `PROZESSWERK_DB_PORT`, `PROZESSWERK_DB_HOST`, `PROZESSWERK_DB_CONTAINERS` and
  `PROZESSWERK_DB_OPTIONS`.
- The engine and the scripts build the database address from these parts.
  `PROZESSWERK_DATABASE_URL` and `PROZESSWERK_DATA_DATABASE_URL` override it.
  They are for Compose, the tests and servers that the parts cannot describe, so
  `env.example` leaves them out.
- Each single sign-on variable is `PROZESSWERK_OIDC_` and the name of the
  setting: `ISSUER`, `CLIENT_ID`, `CLIENT_SECRET`, `SCOPE`, `ACTIVE_KEY`,
  `KEYS`, `GROUPS_CLAIM` and `AUTOCREATE_GROUPS`. Any one of them turns single
  sign-on on, and the server then refuses to start until the required ones are
  set.
- The public origin in the Compose file is `PROZESSWERK_ORIGIN`. No variable
  starts with `PWK_`.
- The key ring for webhook secrets (ADR-0096) is
  `PROZESSWERK_WEBHOOKS_ACTIVE_KEY` and `PROZESSWERK_WEBHOOKS_KEYS`.
- The session settings are `PROZESSWERK_SESSION_SIGNING_KEY` and
  `PROZESSWERK_SESSION_TTL`. Local accounts have
  `PROZESSWERK_LOCALAUTH_ENABLED`, `PROZESSWERK_LOCALAUTH_LIMITS` and
  `PROZESSWERK_LOCALAUTH_PASSWORD_MIN_LENGTH`. The limits have defaults. The
  trusted origins are `PROZESSWERK_BROWSER_ORIGINS` and
  `PROZESSWERK_WEBSOCKET_ORIGINS`.
- One table, `src/prozesswerk/config/environment.py`, maps each name to its
  setting. The engine does not report a name that it does not know.
- The old names have no alias and no fallback.

## Consequences

An installation must rename its variables when it upgrades. Compose stops if a
password is missing. The engine ignores the old single sign-on names, so single
sign-on is off until they are renamed. The same holds for webhooks. If local
login is off too, the server refuses to start.

The names of the settings models in the code do not change.

## History

- 2026-12-28: Accepted.
- 2026-12-29: The variables for webhook secrets are flat too. `PWK_ORIGIN`
  becomes `PROZESSWERK_ORIGIN`. The engine builds the database address. The
  session, login and origin variables lose the nesting. The variables of local
  accounts start with `PROZESSWERK_LOCALAUTH_`, and
  `PROZESSWERK_IDEMPOTENCY_RETENTION` replaces the last nested name.
