# ADR-0062: Coordinate work independently of voting

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/user-stories.md`, `docs/glossary.md`
- **Date:** 2026-12-16

## Context

Two people can each owe a deliverable. Two people can also share one task that
either can finish. Neither case asks them to decide a question. Calling every
submission a vote obscures what must happen next.

## Decision

A process coordinates dependent work. Each activation identifies the work
available now. Assignment determines who can act. The completion rule determines
when enough work is done. A step can require one person, anyone in a group,
everyone or a specified number of people. A parallel join waits for the required
branches, not for a number of people across those branches.

Use a voting round only when the process calls for votes. Only then do choices
such as abstaining from the count or exercising a veto have meaning. The process
defines the business terms, groups and deliverables. The engine has no special
knowledge of Finance or any other example group.

## Consequences

Use task, submission, activation and completion in general requirements. The
same counting machinery can support several completion rules. Ordinary steps use
`pw:completion` (default `one`). Only `pw:quorum` declares a voting step. They
are mutually exclusive. A missing choice on ordinary work means `count`. Never
infer a vote from a missing choice.

Use `POST /tasks/{id}/submissions` and `tasks submit` for both kinds of work.
`TaskSubmitted` records one actor’s response. `ActivationClosed` ends input for
that activation. Its automatic close reason is `completion` for ordinary work
and `quorum` for voting. `StepCompleted` records the resulting output and
successors. The task status is `submitted` and `submitted_seq` identifies its
event. Use these names from the first implementation, without aliases.

## History

- 2026-12-16: Accepted. Clarifies the scope of ADR-0017, ADR-0037, ADR-0040,
  ADR-0044 and ADR-0051.
- 2026-12-16: Replace voting-specific names in the planned submission contract
  and both checklist snapshots before implementing process persistence.
- 2026-12-22: `pw:completion` now accepts `all` as well as `one`. `all` means
  every actor in the activation has submitted, as it does for the vote.
- 2026-12-27: `majority`, `count(n)` and `percent(p)` are built, for work and
  for votes. The engine reads these itself. CEL is needed only for other
  expressions. A step with fewer actors than `count(n)` needs does not open.
