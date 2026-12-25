# ADR-0038: Reverting and reopening a run

- **Status:** Accepted. Amended by ADR-0124.
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Any step may need correcting, including after the process has finished.
Reverting to the immediately preceding step should be easy for the person who
acted there. Reverting further back is a larger change, and only the process
owner should make it.

## Decision

A revert moves the run to an earlier user task. A revert of a completed run is a
reopen, and uses the same rule. The command records `RunReverted` with the
target, the actor, a reason, and whether the run was completed. The current
activation closes: open tasks become unavailable, and submissions already made
stay in the log. A new activation opens on the target step, and its actors are
notified.

Who may revert:

- An actor on an open step may return work to any finished step that leads to
  it.
- Whoever finished a step may take it back until a step directly after it is
  finished.
- The starter may return the run to any finished step.

A revert is refused if it would pass a service task marked
`pw:reversible="false"` (ADR-0039). The refusal names that task.

## Consequences

A revert never deletes history. Service tasks that are reversible run again
under a new activation and a new idempotency key. Effects of irreversible tasks
are never repeated by a revert. Correcting them is outside the engine's scope.

## History

- 2026-12-25: Amended by ADR-0124. Actors on an open step may go back further
  than one step. The branches of a join, the undoing and the storage are decided
  there.
- 2026-12-16: Allow the current actor to return work without a special route.
  The restriction on irreversible service tasks still applies.

- 2026-12-16: Describe reverts independently of voting (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: Decided: reopening completed runs is allowed; the starter may
  revert the immediately preceding step in either capacity; reverts past
  `pw:reversible="false"` are refused.
- 2026-12-13: Rounds are folded into activations (ADR-0044). The rules here
  apply to the activation.
- 2026-12-13: `reverted` is a closure reason, kept separate from routing
  outcomes (data-model.md, activations).
