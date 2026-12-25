# ADR-0114: People lists as participants

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

A participant names one person or one group (ADR-0052). A process often needs a
chosen set of people that is not a group. For example, everyone in Finance
organises a gift for Mary. The designer cannot name Finance without Mary, and
has no way to name the rest. A group also changes over time, and the designer
may not want that change to reach the set.

Alternatives considered:

- Group exclusions, such as "Finance except Mary". The owner rejected them.
- A starter picks the people at run time. This does not cover "everyone", and
  the choice is made by one person, not by the design.

## Decision

A participant may name a people list, a fixed set of explicit people:

```xml
<pw:participant name="party">
  <pw:member person="jane"/>
  <pw:member person="ben" provider="oidc:https://example.org"/>
</pw:participant>
```

A people list has no `person` or `group` attribute, and its only attribute is
`name`. Each member has `person`, and an optional `provider` that defaults to
`local`. A list needs at least one member, and no two members may have the same
person and provider. Deployment resolves each member to a user ID and refuses an
unknown one with the same error as an unknown person.

The list is captured at deployment. Its members are rows in `definition_member`,
and they do not follow group membership. Each active member takes the steps that
name the list, and may start a run if the list is the start rule, as a person
can. Activation checks which members are active.

Storage keeps one `definition_participant` row per participant, with kind
`people` and a null `ref`. A check constraint allows a null `ref` only for
`people`. The member rows reference that participant row. A migration adds the
kind, the nullable `ref` and the member table.

Exclusions are not part of this decision.

## Consequences

A list does not follow group membership changes. A designer who wants the
current members of a group must name the group. Changing a list means deploying
a new version.

Each list adds one row per member. Large lists are possible but not tuned.

The migration changes two check constraints and adds a table. Downgrade refuses
to run while any people list exists, so no stored list is lost silently.

## History

- 2026-12-25: Accepted.
