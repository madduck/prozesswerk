# ADR-0052: Declared actors

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`
- **Date:** 2026-12-13

## Context

Anyone who could be chosen as an actor could also see a run, and a starter could
route work to anyone at all. The set of people a process may involve should be
part of the process, and fixed when it is deployed.

## Decision

A definition declares its actors: named slots, each a person or a group, in the
bundle. Steps refer to slots by name. The set of slots is the set of people the
process can ever involve.

- A step's actor is a slot, a `previous` actor, or the `starter`. A slot must be
  declared.
- A kickoff's first actor is chosen from the declared slots, never typed in as a
  free value. Where a definition does not expose the choice, the first actor is
  fixed.
- Admin reassignment may add only people who belong to declared slots. Adding
  anyone else needs a new deployment of the process.
- A run is visible to its starter, to the people who have been actors on it, to
  auditors and to administrators. A person who is in no declared slot never
  becomes an actor, so never sees a run through the process.

Group slots resolve their membership at activation, as before (ADR-0017). The
declared set itself does not change at run time.

## Consequences

The set of possible actors is readable from the definition, so a designer and a
reviewer can see who a process can reach before it runs. It also closes the
first-actor route that threat T-20 described. New people join through group
membership, not reassignment: a person who joins a declared group can take part
in that group's steps. Admin reassignment is for moving work between people
already in the declared set.

Bind people by `(provider, subject)` at deployment. An omitted provider means
`local`. Pin the resulting user ID, not a mutable display name or email. Pin
group IDs without freezing who belongs to the group until activation. Reject
unknown references rather than assigning a similarly named identity.

## History

- 2026-12-25: Run participants renamed to appointees (ADR-0109).
- 2026-12-22: Amended by ADR-0092. Checklists accept the `starter` and `field`
  actor sources as well as declared participants. People named in a form join a
  run as run participants, not as declared participants.
- 2026-12-20: Terms renamed: a slot is now a participant (ADR-0080). The rules
  are unchanged.
- 2026-12-16: Scope named people to their provider and bind stable IDs at
  deployment.

- 2026-12-15: Require unique slot names and one assignment per task. The XML
  checker rejects direct `person` and `group` sources on tasks.

- 2026-12-13: Accepted. Supersedes the actor sources `person` and `group` in
  ADR-0017 and the free-value kickoff in ADR-0036.
- 2026-12-13: Joining a declared group is the way new people take part.
  Reassignment does not add people from outside the declared set, and needs no
  change for new group members.
