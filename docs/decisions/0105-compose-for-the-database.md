# ADR-0105: Run PostgreSQL with Docker Compose

- **Status:** Accepted
- **Specs:** `docs/repository-setup.md`, `docs/operations.md`, `docs/testing.md`
- **Date:** 2026-12-23

## Context

The development launcher started PostgreSQL through one container engine's
remote command-line tool and its socket. The setup could not be repeated on
another engine, and production had no reference definition at all. A deployment
needs the same service with other settings: a database name, a password from a
file, and no published port.

## Decision

`deploy/compose.yaml` defines the PostgreSQL 17 service, beside the engine
(ADR-0120). Its parameters come from the `.env` beside the file:
`PROZESSWERK_DB_NAME` names the database, and `PROZESSWERK_DB_ADMIN_PASSWORD`
holds the superuser password. Compose passes the password to the container as a
file. The service publishes no port. `deploy/compose.dev.yaml` is a separate
file for development. It defines PostgreSQL alone, on a loopback port that
`env.example` sets, so development needs none of the engine's settings.
`podman-compose` or Docker Compose runs it. The file creates the roles and takes
its passwords from the environment (ADR-0069). It has no defaults, and stops if
one is missing. It runs no migrations. `pwk_migrate` does that.

## Consequences

Production never sees the development port. The two files repeat the PostgreSQL
service, so a change of its image version goes into both. The superuser password
reaches the container as a file (ADR-0120).

The operator needs Compose v2. The launcher no longer checks that the engine
runs rootless. A container from the old launcher is not managed by Compose, so
the operator removes it with the engine before `init`.

## History

- 2026-12-28: The development file only creates the server and its roles. Its
  entrypoint writes the role SQL, because `podman-compose` ignores `configs`.
- 2026-12-28: The superuser password is `PROZESSWERK_DB_ADMIN_PASSWORD`
  (ADR-0136).
- 2026-12-28: The development file creates its roles and runs the migrations
  itself. `scripts.db` keeps only `seed` and `scenarios`.
- 2026-12-28: `compose.dev.yaml` stands alone instead of extending
  `compose.yaml`, which now contains the engine too (ADR-0120).
- 2026-12-28: The Compose files moved to `deploy/`, beside `Containerfile`.
- 2026-12-25: `PWK_DB_PASSWORD_FILE` is replaced by `PWK_DB_PASSWORD` in `.env`,
  because a file path in a shared Compose file breaks when the file is included
  from another directory (ADR-0120).
- 2026-12-23: Accepted.
