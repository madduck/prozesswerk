# ADR-0127: How a step ends chooses the path

- **Status:** Accepted. Amends ADR-0029, ADR-0040 and ADR-0124. Amended by
  ADR-0129.
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`
- **Date:** 2026-12-26

## Context

Every step could end only one way, so every run took the same path. A voting
step needs a second way to end: someone blocks it (ADR-0040). ADR-0029 says that
each outcome needs a path, but not how a designer draws it. The most common wish
after a block is to go back to an earlier step, and the graph has no circles.

ADR-0040 also left a gap. If everyone must count and one person blocks, the
round never reaches its quorum and stays open for ever.

## Decision

### Drawing it

- `pw:veto` on a voting step lets its actors block it.
- An exclusive gateway follows such a step directly. It has one flow for each
  outcome, named with `pw:outcome="ok"` and `pw:outcome="veto"`. We chose the
  gateway over several flows from the step itself, because in BPMN those mean
  that all of them are taken.
- An exclusive gateway without outcomes brings paths together again.

### Going back

- The flow of a block may lead back to an earlier step. The engine then sends
  the run back as a person would (ADR-0124). It records `RunReverted` with the
  blocked step and no actor.
- The target must be done on every way to the blocked step.
- Nobody can undo this: the block would only send the run back again.

### When a vote ends

- A round closes when it reaches its quorum, or when everyone has answered. The
  second case has the close reason `answered`.
- As before, a block does not end the round, and any block makes the outcome
  `veto`.
- A block needs a reason and answers no form.

### Checks at deployment

The engine follows every combination of outcomes and refuses a process that
could open a step twice or wait at a join for ever. A step can take its actors
only from a form that is filled in on every way to it. More than 64 ways, such
as seven votes that do not depend on each other, are refused.

### Who sees what

The run page still does not show everyone how people voted (ADR-0071). The vote
and the reason are visible to the voter, the starter, auditors, administrators
and the actors of the step that the block led to. Everyone on the run sees that
a blocked step sent it back. Webhooks get the vote without the reason.

### How a run ended

`RunCompleted` records the end events that the run reached, and the run shows
their names. A rejected proposal can so end as "Rejected".

## Consequences

Coming steps can now depend on an outcome, so the progress of a run marks those
as not certain. A step that a block only repeats is still certain.

Paths that depend on form values are not covered. The engine cannot read stored
values (ADR-0024), so they need a decision of their own.

Runs that completed before this change have no named end.

## History

- 2026-12-27: Amended by ADR-0129: a vote can also fall short, and `blocks` on a
  task became `unapproved`.
- 2026-12-26: Accepted.
