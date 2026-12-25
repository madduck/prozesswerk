# ADR-0113: Date defaults on forms

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`
- **Date:** 2026-12-25

## Context

A designer wants to suggest a date such as next Thursday. Actors may open the
same step on different days or in different time zones. A start form has no
activation yet.

## Decision

Use `default` for fixed dates and `x-pw-default-date` for calendar rules. Use
the process’s explicit `pw:timeZone`. Store the calculated dates on the
activation. For a start form, calculate them on each read. Return ordinary
`default` annotations to clients. Never supply an omitted answer at submission.

## Consequences

Reopening a task keeps the suggestion, even if time zone rules change. A new
activation gets new suggestions. Working days are out of scope. Reserve
`days_before_deadline` until ADR-0103 supplies a deadline at activation. A later
change to the deadline must not change the suggestion.

## History

- 2026-12-25: Accepted.
