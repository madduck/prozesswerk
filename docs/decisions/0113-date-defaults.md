# ADR-0113: Date defaults on forms

- **Status:** Accepted. Superseded in part by ADR-0126.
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
`default` annotations to clients. At submission, ADR-0126 decides what happens
to an omitted answer.

## Consequences

Reopening a task keeps the suggestion, even if time zone rules change. A new
activation gets new suggestions. Working days are out of scope.
`days_before_deadline` needs a step with a due date (ADR-0125) and counts back
from its local date. A later change to the deadline must not change the
suggestion.

## History

- 2026-12-25: Accepted.
- 2026-12-25: Allowed `days_before_deadline` on steps with a due date.
- 2026-12-26: ADR-0126 supersedes the rule that an omitted answer is never
  supplied.
