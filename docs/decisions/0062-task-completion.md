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
same counting machinery can support several completion rules. Existing names
such as `ApprovalSubmitted`, `RoundClosed` and `/tasks/{id}/votes` do not
require a ballot. This decision changes neither stored events nor wire formats.
Review the definition syntax and the fixture separately before implementing
deployment. Test the checklist without voting rules.

## History

- 2026-12-16: Accepted. Clarifies the scope of ADR-0017, ADR-0037, ADR-0040,
  ADR-0044 and ADR-0051.
