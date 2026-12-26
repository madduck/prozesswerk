# ADR-0125: Due dates that only inform

- **Status:** Accepted. Amends ADR-0103. Review once expiry is built.
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`
- **Date:** 2026-12-25

## Context

ADR-0103 ties a deadline to expiry: the step closes and the run follows another
path. The engine cannot follow different paths yet. People still need to see
when a step is due and what is overdue.

## Decision

- A user task may have one boundary timer with `cancelActivity="false"` and no
  outgoing flow. In BPMN, such a timer does not end its step. It sets
  `deadline_at`, and nothing happens by itself when the time comes.
- The timer has either a duration, counted from when the step opens, or a fixed
  local time such as `2026-02-28 10:30`. A fixed time is the same for every run,
  so a step can be overdue when it opens.
- Weeks and days are calendar days in `pw:timeZone` and keep the time of day.
  Hours and minutes are exact. Months and years are refused, because their
  length is unclear.
- Fixed times, weeks and days need `pw:timeZone`. A local time that the clocks
  skip is a deploy error. A local time that happens twice means the first one.
- `StepActivated` records the instant. A later change to time zone rules does
  not move it.
- A step that a revert reopens keeps the instant of its first activation in the
  run. It may be overdue at once. The date suggestions of its form keep counting
  back from that instant.
- A timer that ends its step, or has an outgoing flow, is refused with
  `unsupported_expiry` until expiry is built.

## Consequences

The engine needs no job and no clock for due dates. Interfaces decide how to
show what is overdue.

When expiry is built, review whether a due date without consequences is still
wanted, and whether a reopened step may expire at once because its time has
already passed.

## History

- 2026-12-25: Accepted.
