# ADR-0032: Form validation: blank is unanswered

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Form validation must be the same for every client. An empty date picker or
person picker submits a shape that an is-none check lets through. Silent
defaults turn mistakes into plausible wrong data.

## Decision

Forms are optional. A task without a form accepts no structured input. Use
`jsonschema` for server-side JSON Schema 2020-12 validation. Use its
`referencing` library to walk subschemata and an empty registry to prevent
network retrieval. Accept only acyclic references to named local definitions.
Require explicit limits for strings and arrays (T-07).

Validation runs on the server at submission. Empty strings, null and empty lists
count as unanswered. A missing or unparseable date and an unknown time zone are
errors. A rejected submission returns the failing fields and never settles a
task. The UI may validate for convenience but never as the only check.

## Consequences

Every client gets the same rules. Any new client inherits validation without
extra code.

## History

- 2026-12-16: Make task forms optional and choose `jsonschema` with local
  references for deployment and submission checks.

- 2026-12-13: Accepted.
