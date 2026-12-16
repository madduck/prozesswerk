# ADR-0013: Event log as the source of truth

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Auditing and debugging need a complete record of what happened. Storing only
current state loses the history.

## Decision

Each run has an append-only event log. Current state is a fold over the log, and
projections are rebuildable. The application role cannot update or delete
events. Replay is a debugging tool: it reproduces a run only while the data it
needs exists, and stops with an error rather than guessing when a value is
redacted.

## Consequences

Event payloads carry a schema version from the first release. Readers handle
every version ever written.

Each `StepActivated` records its parent activation, the activation that caused
it. `StepCompleted` records the activation id, the output, and the activations
it caused. Together these links answer "which steps followed step X", so a
revert can find everything downstream of its target without a stored record of
each routing decision. Routing is deterministic from the recorded output, so the
`FlowTaken` event is not used.

## History

- 2026-12-16: Compare checklist projections under a shared lock on the run. This
  prevents a submission from changing the state between reads. Use recorded
  assignments and thresholds, and report differences without repairing them.

- 2026-12-16: Name the activation, which also identifies any voting round
  (ADR-0044, ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: Causal parent link on `StepActivated`; `StepCompleted` records the
  round and the activations it caused. `FlowTaken` dropped.
