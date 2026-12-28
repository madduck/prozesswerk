# ADR-0131: Escalation when a due date passes

- **Status:** Accepted. Amends ADR-0022, ADR-0103, ADR-0106 and ADR-0125.
  Amended by ADR-0132.
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`,
  `docs/operations.md`
- **Date:** 2026-12-27

## Context

Work that nobody does must be able to go on. ADR-0103 ends a step at its due
date. That is only one answer. Often other people should take over first.
ADR-0022 calls such answers escalation strategies, and leaves open which there
are and whether a timer may have several.

## Decision

### Strategies

- A due date has a list of strategies. Each time it passes, the next one
  applies. Without a strategy, it only informs, as in ADR-0125.
- **Hand over** (`pw:assign`) gives the step to a declared participant or to the
  starter, with a new due date. The people before lose their tasks. The new ones
  start afresh: earlier answers stay in the history and do not count.
- **End the step** comes last, if at all. The run then follows the path that
  leads from the timer. The outcome is `expired`, with the reason `deadline`.
- A participant may be there only for a handover. Its people do not see the run
  before they get the step.
- Nobody takes over a vote. Not voting is an answer too, so nothing waits for
  it. ADR-0132 says what a due date does to a vote.

### Each strategy applies once

- A step that a revert reopens stands as it did: the same people, the same due
  date and the strategies that are left. This also stops a run whose path from
  the timer leads back, because the list ends. Undoing a revert restores the
  step as it was before, with its strategies: the detour does not count.
- If the time of a step has passed already when it opens, a handover applies at
  once, because the new people get time of their own. A step never ends like
  that, because nobody could have done it. It stays open and overdue. The same
  holds for a fixed date before the start of the run.
- A handover to nobody, or to fewer people than the step needs, is skipped. If
  no strategy is left, the people who have the step keep it. This also holds for
  a step that opened late, instead of ending it.

### Answers after the due date

While a strategy is due, the engine refuses answers with `deadline_passed`. The
result then does not depend on how soon the engine looks. If nothing is left to
happen, late answers are welcome.

### How it runs

- The server looks every five seconds for open steps whose time has passed. The
  due dates are in `activation`, so a restart loses nothing. ADR-0103 planned a
  queued job for each step. That job would count from the clock of the database,
  and each revert and undo would have to queue it again.
- This does not need the secrets ring, as webhooks do.
- A handover sets the activation aside, as a revert does, and opens another one.
  So each has its own people, rule and due date.
- When the engine reads a process, it turns the path from the timer into a path
  by outcome (ADR-0127). Checks, replay and reverts need no other rule.

## Consequences

Event order: `EscalationFired`, then either `StepActivated` or
`ActivationClosed`. The first can trigger a webhook, for one step if wanted.

If the server is down, a step escalates late. If nobody can do what follows a
step that ends, the step stays open and takes no answers. The server logs that
once and tries again.

A step whose list is used up can wait for ever. The run shows it as overdue.

Not built: reminders, adding people instead of replacing them, and escalating by
hand.

## History

- 2026-12-27: Accepted.
- 2026-12-28: Amended by ADR-0132, which lets a due date close a vote.
