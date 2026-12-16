# ADR-0020: PgQueuer for background jobs

- **Status:** Accepted, atomic enqueue and worker recovery verified
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Retries, escalations and notifications need a durable queue. Celery's broker
sits outside our database, so enqueueing cannot share our transaction without an
outbox relay.

## Decision

Jobs run on PgQueuer, which stores them in our PostgreSQL database. Enqueueing
shares the event transaction, so a crash cannot leave an event without its job,
or a job without its event. The first implementation task verifies commit and
rollback behaviour.

## Consequences

Celery is rejected unless the team already runs one of its brokers and accepts
an outbox.

## Spike result

PgQueuer 2.3.1 and PostgreSQL 17 passed the commit and rollback checks.
`SyncPsycopgDriver` requires autocommit. An explicit psycopg transaction works
with autocommit enabled, but it gives the application two transaction managers.
Instead, use `SessionDriver` for enqueue. It implements PgQueuer’s `SyncDriver`
protocol with a psycopg `RawCursor` on the SQLModel session’s connection. The
session alone controls commit and rollback. Use the normal PgQueuer drivers for
installation and workers.

The recovery probe starts a separate worker process. Once its handler reports
the picked job, the test kills the worker without shutdown and starts a second
queue manager. After the one-second test heartbeat timeout, the replacement
receives the original job ID and payload under a different owner. The queue
reports successful completion. The test uses public PgQueuer operations only.
This verifies redelivery, not exactly-once execution. It does not resolve an
external call that started before the first worker stopped (ADR-0042).

For rootless Podman, use the
[test instructions](../repository-setup.md#run-the-tests). With Docker running
and the test images available, run
`uv run pytest tests/integration/test_pgqueuer.py --no-cov`. Before commit, the
writer must see both rows and a second connection must see neither. After
commit, the second connection must see both. After rollback, it must see
neither.

## History

- 2026-12-15: Verified redelivery after an abrupt worker process exit.

- 2026-12-13: Accepted.
- 2026-12-14: Added the commit and rollback tests. Both stopped at Docker setup.
- 2026-12-15: The rootless Podman socket was unreachable. Verification remains
  open.
- 2026-12-15: Verified atomic enqueue with an ORM flush and a second connection.
