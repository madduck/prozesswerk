# ADR-0125: Fixed form values, and fields kept out of view

- **Status:** Accepted. Amends ADR-0113.
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-26

## Context

A designer wants a field whose value is the same for every run, such as a
reference code, and fields that the interface should fold away. Werkbank shows
both, but the server must enforce the fixed value, because a client that skips
Werkbank could otherwise store a different one.

## Decision

- A form property may carry `default`, `x-pw-read-only` and `x-pw-internal`.
  Only top-level properties of a task or start form may carry them, as with
  the other `x-pw-*` keywords (ADR-0092).
- The deployment checks each `default` against its property: type, `maxLength`,
  `enum`, bounds and format. It accepts a `default` only on `string`, `integer`,
  `number` and `boolean` fields, and never on `x-pw-person` fields. The
  deployment refuses a value that does not fit with `invalid_form` or
  `invalid_start_form`.
- `x-pw-read-only: true` needs a `default` that is not `""`. The deployment
  refuses it otherwise.
- `x-pw-internal` has no effect on validation. The engine stores it and returns
  it unchanged, as it does `default`.
- On submission, a read-only field that is absent, null, `""` or `[]` stores its
  `default`. A value equal to the `default` is stored as it is. Any other value
  is refused with 422 and the field code `read_only`. Nothing is stored.
- Only read-only fields get a `default` filled in on submission. Other absent
  fields stay absent, as ADR-0113 requires.
- A reopened step shows the earlier answer for a read-only field. Because
  submission always stores the `default`, that answer already equals it, so the
  engine needs no separate rule.

## Consequences

Read-only fields hold the same value in every run, and the server enforces it.
A client that omits such a field still produces a complete record. Clients that
send a different value get a clear refusal, not a silent change.

The engine now accepts `x-pw-read-only` and `x-pw-internal` on top-level
properties, and it still rejects them on nested ones. Before this decision the
engine accepted any `x-pw-*` keyword on a top-level property without checking
it.

Filling defaults for every absent field would reverse ADR-0113. That is not
decided here: see `docs/notes-to-future-self.md`.

## History

- 2026-12-26: Accepted.
