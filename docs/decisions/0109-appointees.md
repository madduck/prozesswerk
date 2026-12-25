# ADR-0109: People picked for a run are appointees

- **Status:** Accepted. Amends ADR-0080 and ADR-0092.
- **Specs:** `docs/glossary.md`, `docs/data-model.md`, `docs/processes.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

"Participant" had two meanings. ADR-0080 uses it for a person or group that a
definition declares. ADR-0092 used "run participant" for a person picked in a
form. The second name also misled: the starter and ordinary actors take part in
a run, but the table held only the people picked in a form.

## Decision

Each term has one meaning:

- A **participant** is a person or group that a definition declares.
- A **member** is a person in a group.
- A **candidate** is a person that a form offers as a choice.
- An **appointee** is a person picked in a form for one run.
- An **actor** is a person who can act on a user task.

The table `run_participant` becomes `run_appointee`. The rules of ADR-0092 are
unchanged.

Alternatives rejected: calling the declaration a candidate. A person declared
for a step is its actor, not a choice, and a declaration also names who may
start a run and who receives a deliverable. The word is also in use for the
people a form offers.

## Consequences

Migration `0035` renames the table and its constraints. The definition syntax
and the API do not change. Recorded events keep their `named` field, because
history is not rewritten (ADR-0013).

## History

- 2026-12-25: Accepted.
