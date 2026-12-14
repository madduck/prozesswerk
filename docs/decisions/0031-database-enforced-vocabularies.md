# ADR-0031: Database-enforced vocabularies and loud writes

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

A typo in a state value once created a state that no query matched, so the run became invisible rather than broken. Best-effort writes once left a run that worked and was never recorded.

## Decision

Event types, run states and outcomes are Postgres enum types or check constraints, generated from one source of truth in code. Every write that matters raises on failure. No write is best-effort.

## Consequences

A new event type or state requires a migration. Failures surface immediately.

## History

- 2026-12-13: Accepted.
