# ADR-0092: Participant selection and later actors

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-22

## Context

A run often needs people who are not known when the process is deployed. A
starter names the team for one run, and a later step must go to one of them.
Before this decision, a step's actor could only be a declared participant or the
first participant chosen from a kickoff enum. The starter could not name people,
and a named person who held no task could not see the run. ADR-0079 deferred the
starter as an actor.

## Decision

1. A form property declares a pool of people with `"x-pw-people"`, which names
   one declared participant. A string property with `"x-pw-person"` picks one
   person from a sibling pool property. A pool field that a later actor depends
   on must be required.
2. The checklist actor sources are `participant`, `starter` and `field`. The
   `field` source names a required pool or person field of an earlier step. The
   starter may be a step's actor, which revisits the deferral in ADR-0079.
3. A submission refuses a value that is not an active member of its pool, with a
   field code, and it stores nothing. A chosen actor who cannot act is refused
   at submission. The run does not park, because the actor is present to correct
   the input (ADR-0021 still covers unattended failures).
4. A person named in a pool or lead field becomes an appointee, recorded in
   `run_appointee` (ADR-0109). Visibility and change notices use that one rule
   (ADR-0072).
5. The assigned actor of a task sees the active members of each pool its form
   draws from, as `candidates` on `GET /tasks/{id}`. This widens ADR-0071, which
   hides group memberships from participants. An administrator gets the same
   `candidates` on `GET /runs/{id}/tasks`, to record a submission for an absent
   person (ADR-0083). Auditors get the tasks without them.
6. `TaskSubmitted` gains `named`, and `StepActivated` gains `actor_source` and,
   for `field`, `source`. Both events use schema version 2. No event type is
   added.
7. Voting is out of scope. An array field used as an actor gives the actor set
   that a later vote will need. Quorum follows under ADR-0040.

## Consequences

A process can now name the team for a run and route a step to the lead the
starter chose. Replay reads the named people from `run_appointee` and from the
submission events, so it does not depend on form values.

Participants who are named learn the display names of the other members of the
pool, which is wider than ADR-0071 allowed. A pool's members are visible only to
the assigned actor of a task that draws from it, and to administrators, who can
read every group anyway.

Membership is checked at submission and fixed when the step starts (ADR-0017). A
person removed from a group after that keeps their task.

Version 1 events keep their meaning. A missing `actor_source` reads as
`participant`.

## History

- 2026-12-25: Administrators get the candidates of a run's open tasks. Without
  them, they could not record a step that asks for people.
- 2026-12-25: Amended by ADR-0110. A start form may pick people, and a step may
  take its actor from it.
- 2026-12-25: Run participants renamed to appointees (ADR-0109).
- 2026-12-22: Accepted.
