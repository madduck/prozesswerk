# ADR-0055: Availability and recovery targets

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-13

## Context

The availability target is 99.9% per calendar month (ADR-0025). That allows about 43 minutes of downtime, which a single database host cannot reliably meet.

## Decision

Target availability is 99.9% per calendar month. Recovery point objective is 5 minutes, from continuous WAL archiving. Recovery time objective is 30 minutes. The database runs on managed PostgreSQL with automated failover.

## Consequences

Archiving must complete at least every 5 minutes, which sets the WAL archive timeout. Managed failover is the first choice for the database, so a restore is the fallback, not the plan.

## History

- 2026-12-13: Accepted.
