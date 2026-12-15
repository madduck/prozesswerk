# ADR-0030: No sweeper and no run lease

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

An earlier design used a sweeper to re-enqueue work that might be missing, a
workaround for a system that could not enqueue atomically with its state
changes. Run leases were proposed for detecting dead runs. Both are unnecessary
when enqueueing is transactional and the job queue handles worker failure.

## Decision

The sweeper is removed. Every event that needs future work enqueues its job in
the same transaction, so an active run always has a pending job. Crashed workers
are handled by PgQueuer's heartbeat and requeue. There is no run lease.
`prozesswerk queue check` lists active runs without a pending job. It reports
them and changes nothing.

## Consequences

This relies on transactional enqueueing, verified by the PgQueuer check (the
first implementation task). If that check fails, this ADR is reopened and a
liveness mechanism is designed then.

The worker crash test in ADR-0020 verifies that another worker can claim the
same job after its heartbeat expires. It covers jobs already in the queue, not
whether a waiting run requires a job.

## History

- 2026-12-15: Confirmed stale job recovery with a second worker.

- 2026-12-13: Accepted.
