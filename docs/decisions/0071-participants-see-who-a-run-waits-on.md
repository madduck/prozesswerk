# ADR-0071: Participants see who a run waits on

- **Status:** Accepted. Amended by ADR-0123. Amended by ADR-0129.
- **Specs:** `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-19

## Context

A run often stops because one person has not done their part. The run view
listed only the IDs of its open steps. A participant could not see the step
names or who the run was waiting on. Only administrators can turn a user ID into
a name. Showing names to other participants reveals personal data, so this needs
a decision.

## Decision

Everyone who can see a run sees each open step with its ID, its name from the
pinned definition, and the people whose tasks on it are still waiting. Each
person is shown by user ID and display name only. Email addresses, group
memberships and form data stay hidden. This list answers only who the run waits
on, so actors who have finished are not in it. The progress of the run names
them (ADR-0123).

`active_steps` in the run view changes from a list of step IDs to a list of
these objects. `GET /runs` uses the same shape.

When voting steps exist, the list shows who has not yet voted. It never shows
how anyone voted.

## Consequences

A client can show who or what holds up a run in one request. Participants learn
the display names of the other actors on the run's open steps. Clients that read
`active_steps` as strings must change.

## History

- 2026-12-27: Amended by ADR-0129: whoever closes a vote sees how people voted.
- 2026-12-25: Amended by ADR-0123. People who have finished a step are no longer
  hidden. This record had left them out without a reason.
- 2026-12-19: Accepted.
- 2026-12-22: Amended by ADR-0092. The assigned actor of a task also sees the
  active members of each pool that the task's form draws from, as `candidates`.
  Group memberships stay hidden from everyone else.
- 2026-12-25: Amended by ADR-0110. A person who may start a definition also sees
  the active members of each pool that its start form draws from.
