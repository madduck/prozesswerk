# ADR-0017: Actor resolution and quorum

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Actors must be fixed when a step starts, or replay and audit cannot say who was
entitled to act. Quorum must be explicit and must not silently clamp. A task
shared by several actors would make worklist queries ambiguous.

## Decision

Each user task has one actor source: `starter`, `previous`, `person` or `group`.
It resolves at activation and is frozen in `StepActivated`. Each activation
creates one task row per actor, so every row has exactly one actor. The
completion threshold is a CEL expression evaluated once at activation. It must
give an integer from 1 to the number of actors. Otherwise the run parks. Count
distinct actors who finished their work. On voting steps count only qualifying
votes and apply ADR-0040. `previous` on a threshold step refers to the actors
whose submissions met the threshold.

## Consequences

The worklist is a single indexed read on actor and state. Deep links map to
exactly one row. Store `completion_expr` and `completion_result` on the
activation, not each task. Check both completion and quorum rules. Literal
arguments are checked at deploy time, and runtime results are checked at
activation.

## History

- 2026-12-16: Share completion fields between ordinary work and voting
  (ADR-0062).

- 2026-12-16: Distinguish completing work from voting (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: One task row per actor per round. Quorum computed as a count over
  approvals, not stored on a task.
- 2026-12-13: Quorum is now a multi-run completion condition for auto-advancing
  steps. Confirmation after quorum keeps the round open (ADR-0040).
- 2026-12-13: One task row per actor per activation is confirmed. Data model:
  `task`, with the vote held on the row.
- 2026-12-13: Actor sources now use declared slots (ADR-0052).
- 2026-12-13: Confirmed: group membership is frozen at activation. Late joiners
  take part from the next activation only.
