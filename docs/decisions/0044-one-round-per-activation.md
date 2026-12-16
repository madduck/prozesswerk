# ADR-0044: At most one voting round per activation

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/data-model.md`
- **Date:** 2026-12-13

## Context

A round is one opportunity for a set of actors to vote. Compare mode was the
only source of repeated rounds within a step, and it is withdrawn (ADR-0040).
Revert was the other source, and it re-opens a step.

## Decision

A voting step has one round per activation. Other steps have none. Submissions
attach to the activation. For voting, the same activation records quorum, count,
veto status and outcome. A revert does not add a round to an existing
activation. It closes the activations downstream of the target as `reverted`,
and opens a new activation of the target step, linked to the `RunReverted` event
by sequence number. Prefill comes from the latest submission in the previous
activation of that step (ADR-0037).

## Consequences

Simpler data model, with one fewer table and no per-round numbering. The term
"round" stays in the specs as the name for a user task's activation in its
voting phase, but it is no longer a separate entity. If a future feature needs
several rounds in one activation, this decision is revisited.

## History

- 2026-12-16: Limit the one-round rule to voting steps (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: Confirmed. A reverted activation keeps any outcome it had settled
  with, and is closed as `reverted`. The new activation is the open one.
- 2026-12-13: Consistency pass. `closed_reason` renamed to `close_reason`,
  carrying the round close reasons as well as `reverted`. `next_attempt_at`
  added for retries. Service resolution columns added to `service_attempt`.
