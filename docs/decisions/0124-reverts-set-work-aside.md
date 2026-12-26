# ADR-0124: A revert sets work aside, and can be undone

- **Status:** Accepted. Amends ADR-0038. Amended by ADR-0127.
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`,
  `docs/user-stories.md`, `docs/threat-model.md`
- **Date:** 2026-12-25

## Context

ADR-0038 decided that a run can go back to an earlier step. It left open what
happens after parallel branches join, and it let people on an open step go back
only to the step directly before theirs. A person who found a mistake further
back then had to bother someone who had done nothing wrong, and the outcome was
the same. Nobody could take back a revert made by mistake.

## Decision

### What a revert does

- A revert goes to one finished step. It sets aside that step and every step
  that follows from it, finished or open. Everything else stands. After a join,
  the person therefore chooses a branch, and the other branch keeps its result.
- An activation that is set aside is marked with the sequence number of the
  event (`reverted_seq`). How it ended stays recorded. Its waiting tasks close.
  Only unmarked activations count: for routing, worklists, shared values and the
  people a later step takes from a form.
- The step then opens as a new activation. Its actors are resolved again, so
  they are the members of today. If nobody is left, the revert is refused.
- A completed run is running again.

### Who may do it

- The starter: to any finished step.
- Someone on an open step: to any finished step that leads to it. They may have
  submitted already, if the step still waits for others.
- Whoever finished a step: to that step, until a step directly after it is
  finished. In a completed run this leaves the last step.
- Nobody else, administrators included.

It may set aside work of other people. They worked from something that was
wrong, and their earlier answers come back as a starting point (ADR-0037).

### The reason

A reason is required. It can be personal, so only the actors of the reopened
step, the person who sent the run back, the starter, auditors and administrators
read it. Everyone else on the run sees that it went back, when and by whom.
Webhooks get the event without the reason.

### Undoing a revert

- Only the latest revert that still applies can be undone. Earlier ones follow
  one by one.
- Whoever made it may undo it until someone submits work on a step that it
  reopened. Work in a branch that it did not touch does not count.
- An administrator may undo it at any time while the run is running or
  completed. If that sets newer work aside, a reason is required.
- What the revert set aside counts again, with the same tasks. What was opened
  in its place is set aside. If the other branches moved on meanwhile, the next
  step opens, or the run completes. A run that was complete before completes
  again, with a new time.
- It is refused if a task would return to someone whose account is not active.

### Events

`RunReverted` records the target, the steps set aside with it, the reason and
whether the run was complete. `RevertUndone` records which revert it undoes, the
steps with work it sets aside, and the reason. Nothing is deleted.

## Consequences

Reverting and undoing share one rule with replay, so an audit can check them.
Every query that asks which step is open, done or shared must ignore marked
activations.

`close_reason` does not gain the value `reverted`, as the data model had
planned. It would have overwritten how a step ended, and an undo could not have
restored it.

Receivers of webhooks can see a step completed more than once, and a run
completed twice. They must take the last event by `seq`.

An undone revert cannot be repeated with one command. Send the run back again.

Rejected: letting an administrator restore any earlier state. Reverts already
undo in order, and a free choice would need a rule for every combination.

## History

- 2026-12-26: Amended by ADR-0127: a blocked step can send a run back.
- 2026-12-25: Accepted.
