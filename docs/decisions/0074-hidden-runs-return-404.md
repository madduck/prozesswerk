# ADR-0074: Hidden runs and tasks return 404

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/user-stories.md`, `docs/threat-model.md`
- **Date:** 2026-12-19

## Context

Run reads returned 403 when the caller could not see a run and 404 when the run
did not exist. The two answers told a caller which run ids exist. Task reads and
submissions had the same gap, and the threat model already required 404 for a
non-actor (T-01).

## Decision

- A run the caller cannot see gives 404, the same as an unknown run. This covers
  the run, events, deliverables and replay routes.
- A task the caller is not assigned to gives 404, on read and on submission.
- Failing the start rule stays 403. The caller already holds the definition id,
  and the start rule is part of the definition, so hiding it adds nothing.
- Permission denials for administration and deployment are unchanged. They do
  not reveal run or task ids.

## Consequences

A 404 can mean either "does not exist" or "not yours". Clients must not use it
to tell the two apart. Clients that branched on 403 for runs must branch on 404.

## History

- 2026-12-19: Accepted.
