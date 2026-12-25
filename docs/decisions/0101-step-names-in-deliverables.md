# ADR-0101: Name the steps in a run's deliverables

- **Status:** Accepted
- **Specs:** `docs/api.md`
- **Date:** 2026-12-22

## Context

`GET /runs/{id}/deliverables` groups fields by step ID. A step ID is a unique
text identifier that the designer chooses, such as `draft`. It can carry meaning
for people who work with the API. It is still an identifier, not a label. The
label is in the definition's BPMN, which only administrators can read. A client
could therefore show other readers only the ID of a finished step.

## Decision

Keep the step ID as the key of `steps`. Add `names`, an object that maps each
step ID in `steps` to its label from the pinned definition. The value is null if
the definition sets no label.

Add `labels`, which maps each step ID in `steps` to the titles of its fields. A
title is the `title` that the step's form, or the start form, gives a field. A
field without a title is left out, so a client falls back to the field name.
People who read a value then see the words that the person who entered it saw.

## Consequences

The change only adds a field, so existing clients keep working (ADR-0045).
Labels need not be unique, so clients must still use the ID to refer to a step.
`names` covers only the steps the reader can already see, so it reveals no
others. `labels` covers only the fields returned, for the same reason.

## History

- 2026-12-25: `labels` added, with the titles of the fields returned.
- 2026-12-22: Accepted.
