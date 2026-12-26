# ADR-0123: Everyone on a run sees its whole progress

- **Status:** Accepted. Amends ADR-0071. Amended by ADR-0127.
- **Specs:** `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

The run view lists only open steps and the people they still wait on (ADR-0071).
It answers what holds up a run, but not how far the run is. People could not see
which steps were done, who had done them or what was still to come. Only the
starter, auditors and administrators could find out, by reading the events.

ADR-0071 left out people who had finished because its question did not need
them. It gave no reason to hide them, and there is none: the same people saw
those names while the step waited on them.

## Decision

`GET /runs/{id}/activations` answers everyone who can see the run:

- `items` has one entry for each time a step opened, oldest first. Each has the
  step's ID and name, when it opened and closed, its deadline, and a status:
  `open`, `done`, or `stopped` if the run was cancelled while the step was open.
- `waiting_on` names the people whose task still waits. `done_by` names those
  who have submitted. People whose task closed because others finished the step
  first are in neither.
- `proxy` is true in `done_by` if an administrator recorded the submission for
  that person (ADR-0083). Otherwise the list would claim that they did it
  themselves. The administrator and the reason stay in the events.
- `upcoming` names the steps that have not opened, in the order of the flow. It
  is empty once the run has ended.
- People are shown by ID and display name only. Submitted values, votes and
  group memberships stay out. For a voting step the answer shows who has voted,
  never how.

The answer has no pages. A run opens each step once, so the definition bounds
its length.

`active_steps` in the run view stays as it is. It keeps the run list short.

## Consequences

An interface can show a run from its first step to its last with one request.
Participants learn the names of later steps, which only designers and
administrators could read before.

Every step in `upcoming` will open, because a definition cannot branch on a
condition yet. When it can (ADR-0029), `upcoming` must say which steps may be
skipped. Reverts (ADR-0038) add an entry for each new opening, and paging then
needs another look.

## History

- 2026-12-26: Amended by ADR-0127: the people concerned see how someone voted.
- 2026-12-25: Accepted.
