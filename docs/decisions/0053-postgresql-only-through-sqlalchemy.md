# ADR-0053: PostgreSQL only, through SQLAlchemy

- **Status:** Accepted
- **Specs:** `docs/operations.md, docs/data-model.md`
- **Date:** 2026-12-13

## Context

The engine's durability depends on transactions, enum types, row locks and
partial indexes. Supporting several databases would multiply that testing. But
the code should not lock us to one database without need.

## Decision

PostgreSQL is the only officially supported database. It is already required by
PgQueuer (ADR-0020), so it is kept. Code uses SQLModel and SQLAlchemy
abstractions wherever they can express the need. Any PostgreSQL-specific feature
(dialect enums, partial unique indexes, `SELECT ... FOR UPDATE`, queue library
internals) must be isolated in a named module, with a comment saying why, and
recorded in this ADR's History.

## Consequences

Tests run against PostgreSQL, so dialect features are exercised, not assumed.
Moving to another database later means revisiting the listed features, not
rewriting the model.

## History

- 2026-12-17: Administration uses conflict-safe inserts, transaction advisory
  locks for retries and a table lock for membership changes (ADR-0067).

- 2026-12-16: `prozesswerk.api.work` locks each command key until commit.
  `prozesswerk.processes.execution` locks the run before reading task state.

- 2026-12-16: `prozesswerk.db.runs` uses JSONB and partial unique indexes.
  Migration `0014` locks the run table during its downgrade check.

- 2026-12-16: `prozesswerk.processes.deployment` uses a transaction advisory
  lock to serialise assignment of version numbers and retry keys.

- 2026-12-16: `prozesswerk.db.definitions` uses `NULLS NOT DISTINCT` to prevent
  duplicate start rules with a null reference (migration `0012`).

- 2026-12-15: `prozesswerk.auth.device` locks the grant row during a poll.

- 2026-12-15: `prozesswerk.api.browser` consumes a login attempt atomically with
  `DELETE ... RETURNING`.

- 2026-12-15: `prozesswerk.auth.sessions` uses `pg_advisory_xact_lock` on a
  64-bit digest of provider and subject. First login cannot lock an absent row.
  A hash collision only serialises unrelated logins. The identity lookup still
  uses both full values.

- 2026-12-13: Accepted.
- 2026-12-15: `prozesswerk.auth.local` uses `ON CONFLICT DO NOTHING` and locks
  login counters in IP then username order.
- 2026-12-15: `prozesswerk.auth.sessions` locks matching sessions with
  `FOR UPDATE` and uses a fresh `READ COMMITTED` statement to detect concurrent
  rotation.
- 2026-12-13: Confirmed. PostgreSQL stays, as PgQueuer requires it.
- 2026-12-15: `migrations/env.py` selects the owner with `SET LOCAL ROLE`.
  Migration `0003` sets grants (ADR-0060).
- 2026-12-15: `prozesswerk.queue.driver` uses a psycopg raw cursor for
  PgQueuer’s PostgreSQL parameters (ADR-0020).
- 2026-12-15: `prozesswerk.auth.groups` locks the user row during sync and uses
  `ON CONFLICT DO NOTHING` when creating groups concurrently.
- 2026-12-15: `prozesswerk.auth.bootstrap` uses
  `LOCK TABLE group_membership IN SHARE ROW EXCLUSIVE MODE` to serialise the
  first grant and `session_user` for the actor.
