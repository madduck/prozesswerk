# ADR-0111: Later steps read declared start values

- **Status:** Accepted. Amends ADR-0066 and ADR-0079.
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

A starter can describe the work in the start form. The people who do the work
could not read those values: `pw:input` (ADR-0066) names an earlier step, and
the start form is not a step.

## Decision

A step may declare a start form field as an input. `pw:input` names the start
event's ID as its `step`, as the `field` actor source does (ADR-0110). The rules
of ADR-0066 apply: only the step's actor can read the field, only while their
task waits, and only the fields declared.

`GET /runs/{id}/deliverables` returns the values under the start event's ID.
Deployment refuses an input that names a field the start form does not declare.

Alternative rejected: every later step reads every start value. The designer
could not keep a value from a step, unlike values from task forms.

## Consequences

Start values and task values follow one sharing rule. The starter reads the
start values they wrote through the API, as they read their own submissions
(ADR-0066). `pw:deliverable` remains limited to task fields.

## History

- 2026-12-25: Accepted.
- 2026-12-31: The starter reads their own start values through
  `GET /runs/{id}/deliverables`. The first version left them out.
