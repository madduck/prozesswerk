# ADR-0110: Picking people in a start form

- **Status:** Accepted. Amends ADR-0079 and ADR-0092.
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`,
  `docs/user-stories.md`, `docs/threat-model.md`
- **Date:** 2026-12-25

## Context

A starter often knows who should do the first step. ADR-0092 lets a person pick
people in a task form, but not in a start form. The starter therefore had to
start the run and then complete an extra task, only to say who does the work.
`first_participant` (ADR-0079) does not help: it offers declared participants,
not the members of a group.

## Decision

1. A start form may use `"x-pw-people"` and `"x-pw-person"`, with the rules that
   task forms follow.
2. A step may take its actor from a required people field of the start form. The
   `field` source names the start event's ID as its `step`.
3. The engine checks each person when the run starts. It refuses anyone who is
   not an active member of the pool, with a field code, and creates no run.
4. `RunStarted` gains `named`, as `TaskSubmitted` has, and then uses schema
   version 2. The people picked become appointees of the run from its first
   event (ADR-0109).
5. `GET /definitions?startable=true` and `GET /definitions/{id}` return
   `candidates`: the active members of each pool that the start form draws from,
   by user ID and display name. Someone trusted to start a process for a group
   may see who is in it. For anyone who may not start that version, `candidates`
   is empty. That includes everyone for an older version, because only the
   latest can be started. The full list never names anyone.

Alternative rejected: a separate route for candidates. The definition already
carries the start form, so a second route would only add a request.

## Consequences

One request can start a run and give its first task to the right person. Replay
reads the people from `RunStarted`, so it does not depend on form values.
Version 1 events keep their meaning. No migration is needed.

The list can name people for processes that the user never starts, which costs
time if groups are large. It can also be out of date by the time the user starts
a run. The engine checks again at the start.

A webhook bound to `RunStarted` now receives the user IDs of the people picked,
as one bound to `TaskSubmitted` already does.

## History

- 2026-12-25: Accepted.
