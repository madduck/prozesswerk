# ADR-0021: Service tasks, retry policies and parking

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

External services fail transiently. Retrying without limit wastes capacity, and stopping for an administrator breaks unattended operation.

## Decision

A step selects a named retry policy with `pw:retry policy`. The policy is copied into the definition at deploy time. The default `standard` policy makes four attempts with waits of one, five and thirty minutes, then the step's `onExhausted` target runs, or the run parks. A parked run retries at the policy's park interval indefinitely and resumes when the cause clears. Every attempt sends the same idempotency key.

## Consequences

A parked or retrying run's next attempt is enqueued in the same transaction that records `RetryScheduled`, so pruning finished jobs cannot strand a run. Pruning never touches events. No sweeper is needed (ADR-0030).

## History

- 2026-12-13: Accepted.
- 2026-12-13: Removed the sweeper from the design. Scheduling is transactional (ADR-0030).
- 2026-12-22: The `standard` schedule and jitter now apply to webhook delivery,
  as ADR-0094 records. Service tasks still follow it as planned.
