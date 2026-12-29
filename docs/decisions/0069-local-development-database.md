# ADR-0069: Name the local development database

- **Status:** Accepted
- **Specs:** `docs/repository-setup.md`
- **Date:** 2026-12-19

## Context

The development launcher stores application tables in `postgres`, the default
administrative database. The connection URL does not identify it as a
Prozesswerk development installation.

## Decision

Create a database named `prozesswerk_dev` when the launcher creates a container.
Use it for all development connections. Leave existing containers unchanged.

## Consequences

The default administrative database stays separate from the application. Older
development containers need a reset to use the new name.

## History

- 2026-12-19: Accepted.
- 2026-12-22: `init` keeps the superuser password in `.dev/postgres` and gives
  every database role the same password, so that the database tests can use this
  server. They create their own databases and never use `prozesswerk_dev`.
- 2026-12-23: The launcher runs PostgreSQL with Docker Compose instead of a
  container engine's command-line tool (ADR-0105). The database name is
  unchanged.
- 2026-12-28: Passwords come from `PWK_*` environment variables with fallbacks,
  and nothing is written to disk. Compose creates the roles and runs the
  migrations. The `start`, `stop`, `reset` and `init` actions are gone.
- 2026-12-28: The password variables are `PROZESSWERK_DB_*_PASSWORD` (ADR-0136).
- 2026-12-28: The settings are in `env.example`, which replaces
  `deploy/dev-server.env`. `scripts.migrate` runs the migrations. Compose no
  longer does.
- 2026-12-28: `scripts.run_tests` creates a test database for each branch on
  this server, migrates it and drops it. The fixtures no longer look for
  databases of crashed runs.
- 2026-12-29: The scripts have commands: `pwk_migrate`, `pwk_db` and
  `pwk_run_tests`. The default password is `changeme1234`, which meets the
  default minimum length.
- 2026-12-29: The fallback passwords in Compose and the service that warned
  about them are gone. The defaults are in `env.example` only.
