# ADR-0025: Scale, availability and deployment

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Expected load is low, in the tens of runs and events per day. Consistency and recovery matter more than throughput.

## Decision

A single worker process is sufficient for now. Consistency comes from transactions. Resumption comes from the event log and transactional enqueueing (ADR-0030), so a restarted worker continues where it left off. No latency target is set for the engine: the UI receives updates over WebSockets. The availability target is 99.9% per calendar month.

## Consequences

PgQueuer leases make adding workers safe later. Scaling is not designed for now.

## History

- 2026-12-13: Accepted.
- 2026-12-13: Availability target set to 99.9% per calendar month.
- 2026-12-13: Removed the sweeper from the resumption design (ADR-0030).
- 2026-12-13: No load test planned. Revisit on the triggers in the notes file.
