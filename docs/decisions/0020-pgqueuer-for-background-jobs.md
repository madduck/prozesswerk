# ADR-0020: PgQueuer for background jobs

- **Status:** Accepted, transactional enqueue is verified first
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Retries, escalations and notifications need a durable queue. Celery's broker sits outside our database, so enqueueing cannot share our transaction without an outbox relay.

## Decision

Jobs run on PgQueuer, which stores them in our PostgreSQL database. Enqueueing shares the event transaction, so a crash cannot leave an event without its job, or a job without its event. The first implementation task verifies commit and rollback behaviour.

## Consequences

Celery is rejected unless the team already runs one of its brokers and accepts an outbox.

## History

- 2026-12-13: Accepted.
