# ADR-0080: Participants replace slots

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`,
  `docs/glossary.md`
- **Date:** 2026-12-20

## Context

ADR-0052 declares a definition's people as named slots. "Slot" suggests a free
position that fills up later, not a fixed name bound to a person or group. The
code also called the step's assignee an actor, and "actor" means the person who
acts (`actor_id`, `actors` in run payloads). Using "actor" for the declaration
would make one word mean three things.

## Decision

A declared slot is a **participant**. The name is one word, and it is the BPMN
term for an entity in a process.

- The declaration is `<pw:participants>` with
  `<pw:participant name=… person=… |group=…/>`. A step's assignment keeps the
  `<pw:actor>` element, with `source="participant"` and `ref` naming a declared
  participant.
- `definition_actor` becomes `definition_participant`. `activation.actor_slot`
  becomes `activation.participant`, and `actor_source` takes the value
  `participant`.
- Responses use `participants` where they listed declared names. The start
  request's `kickoff.first_actor` becomes `first_participant`. The problem type
  `unknown_actor_slot` becomes `unknown_participant`, and its field `slot`
  becomes `participant`.
- Stored bundles that use the old syntax no longer deploy. No bundles are in
  use, so no conversion is provided.

A person picked in a form for one run is an appointee, not a participant
(ADR-0109).

## Consequences

The word `actor` keeps only its meaning as the person who acts. Migration `0020`
renames the table, the column and the stored `actor_source` values. Event
payloads are unchanged.

## History

- 2026-12-25: Amended by ADR-0109. `participant` no longer also names a person
  who takes part in a run.
- 2026-12-20: Accepted. Renames the terms of ADR-0052 and ADR-0079 without
  changing their rules.
