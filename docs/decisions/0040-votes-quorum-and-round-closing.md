# ADR-0040: Votes, quorum and round closing

- **Status:** Accepted. Amended by ADR-0127 and ADR-0129.
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

On a voting step, quorum must be reached by votes, but reaching it should not
always end the decision. Some processes auto-advance; others need a confirmation
after quorum, during which outstanding actors may still vote. Compare-mode data
agreement adds complexity without a use case, so it is removed. Blocking must be
a real option, distinct from disagreement.

## Decision

These rules apply only when the definition calls for a vote. Each actor may cast
at most one vote per round: `count`, `note`, or `veto`. `count` counts toward
quorum. `note` is recorded and has no effect on quorum or on the outcome. `veto`
is available only where the step allows it (`pw:veto`, default not allowed). A
block is a veto. It is recorded at once, but it does not end the round. When the
round closes, any block makes the outcome `veto`, even if quorum was reached.
Quorum is a multi-run completion condition for auto-advancing steps, which then
cancel outstanding runs. For a step that requires confirmation after quorum,
quorum is recorded but does not end the round, and outstanding actors may still
vote. The round closes when a named actor closes it manually (`pw:close`), or
its deadline passes. A block does not close the round. Closing with quorum and
no block gives `ok`. Closing without quorum gives `expired`, unless the process
owner forces it (ADR-0041 covers owner overrides), which gives `forced`. Manual
close is an engine command recorded as `ActivationClosed`, not a BPMN message
event, which keeps the subset small.

## Consequences

Votes and round closure are fully recorded, so the round's state at closure is
always reconstructable. Compare-mode data agreement is removed, and with it
`ComparisonFailed`. Multi-run support must be verified in the SpiffWorkflow
spike, because the engine cancels outstanding runs itself in auto mode. Blocking
default is not allowed, so a step that must allow blocking says so.

## History

- 2026-12-28: A deadline can close a round (ADR-0132). Forced advance and owner
  proxy votes are still not built.
- 2026-12-27: Abstaining and closing by hand are built. Amended by ADR-0129:
  `pw:note` allows abstentions.
- 2026-12-26: Blocks are built. Amended by ADR-0127: a round also closes when
  everyone has answered.
- 2026-12-22: First cut. Only `count` votes are built, with the built-in quorums
  `all` and `one`. Reaching quorum closes the round as `ok` with close reason
  `quorum`, and the step auto-advances. There is no manual close, `veto`,
  `note`, proxy vote, deadline or forced advance yet. A round below quorum stays
  open.
- 2026-12-16: Record voting closure with the shared activation event (ADR-0062).

- 2026-12-16: Scope voting rules to explicit voting steps (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: A block no longer ends the round. It vetoes approval at close.
- 2026-12-13: Rounds are folded into activations (ADR-0044). The rules here
  apply to the activation.
