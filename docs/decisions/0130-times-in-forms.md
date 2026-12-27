# ADR-0130: Times of day in forms

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`
- **Date:** 2026-12-27

## Context

A form can ask for a date but not for a time of day. Designers need a time
alone, or a date with a time, and want to suggest each part separately. A time
is ambiguous without a time zone, and the people in one run can be in different
zones. The formats `time` and `date-time` of JSON Schema require seconds and an
offset, which nobody types into a form.

## Decision

- A string field asks for a date (`format: "date"`), a time (`"time-local"`,
  `HH:MM`) or both (`"date-time-local"`, `YYYY-MM-DDTHH:MM`). The new names are
  from the OpenAPI format registry. The engine is stricter than the registry and
  refuses seconds.
- Every time is in the zone of the process, `pw:timeZone`, which due dates
  already use. Deployment refuses a time field without it. A field cannot name
  another zone.
- `time_zone` on tasks and definitions tells clients which zone to show.
- The engine stores the text as entered. It does not convert it to an instant,
  and it does not refuse a time that the clocks skip or repeat.
- A complete `default` works as on any field (ADR-0126). On a date with a time,
  `x-pw-default-date` and `x-pw-default-time` suggest one part each. If both are
  present, the engine joins them into a `default`. One part alone is only a
  suggestion for the client to show: a submission that leaves the field out
  stores nothing.

## Consequences

An answer means the same for everyone, whatever zone their device uses. A
designer cannot ask for a time in the zone of the person who answers.

Anything that later computes with such a value must apply the zone and decide
what to do with skipped and repeated times.

Clients that do not know the new formats must refuse the form or treat the field
as text. The engine checks the value in either case.

## History

- 2026-12-27: Accepted.
