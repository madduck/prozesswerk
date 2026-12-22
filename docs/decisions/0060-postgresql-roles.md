# ADR-0060: Separate PostgreSQL ownership from runtime access

- **Status:** Accepted
- **Specs:** `docs/operations.md`, `docs/auth.md`
- **Date:** 2026-12-15

## Context

A table owner can change grants and drop the table. The application cannot own
an append-only audit log. A managed database can also restrict role creation.

## Decision

The operator provisions non-login roles. The migration login can assume
`prozesswerk_owner`. The runtime login inherits `prozesswerk_app` only. Alembic
uses `SET LOCAL ROLE prozesswerk_owner` and grants permissions on individual
tables. Migration `0003` grants only select and insert on `system_event` to the
application. Migrations never create roles. Use `prozesswerk_data` for the
separate access path to sensitive form values.

## Consequences

Use distinct login credentials for migrations and runtime. Bootstrap uses
runtime access. The deployment must protect ownership, schema creation and role
membership. These grants protect existing entries against the application, not
against the database owner. They do not prove that new entries are truthful.

Readiness uses the runtime connection and compares the stored revision with the
head built into the application. Grant `SELECT` on `alembic_version`, not
migration rights. A failed check returns 503 without database details. The
separate liveness check makes no database query.

## History

- 2026-12-22: Downgrades run as the migration owner and refuse to drop stored
  data (ADR-0099). No grants change.

- 2026-12-16: Migration `0014` gives the runtime insert-only access to form
  values and read and insert access to events. `prozesswerk_data` can read form
  values. The runtime cannot change the version pinned to a run.

- 2026-12-15: Migration `0011` grants read-only access for readiness.

- 2026-12-15: Accepted. Verified permissions with separate PostgreSQL 17 logins.
