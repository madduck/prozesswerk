# ADR-0098: Deadline order for task lists

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/data-model.md`
- **Date:** 2026-12-22

## Context

`GET /tasks` and `GET /runs/{id}/tasks` sorted by task ID. Task IDs are random,
so that order told nobody what to do next. The order should follow deadlines
(US-DIS-04). Boundary timers (ADR-0022) are not built, so no activation has a
deadline yet. The sort key must exist before the first timer does.

## Decision

- The deadline belongs to the activation, because ADR-0022 measures it from
  activation. All tasks of one step share it. `activation.deadline_at` is a
  nullable timestamp with a zone (ADR-0028). Nothing writes it yet.
- Open tasks sort by `deadline_at`, soonest first, with unset deadlines last.
  Equal deadlines, and unset ones, sort by when the activation opened. The task
  ID is the final tie-break, so the order is total and paging is stable.
- The cursor is an opaque string. It names the position of the last task on the
  page: its deadline or none, its activation's start time, and its task ID. The
  server does not look the cursor up (ADR-0097). A cursor that does not parse
  returns 422.
- `TaskView` exposes `deadline_at`, null while unset, as RFC 3339 with a zone.

## Consequences

Until timers land, every deadline is null, so the order is by when the step
opened, then by task ID. Tasks of one step share a deadline and a start time, so
they stay in task-ID order among themselves.

The cursor changes from a UUID to a string. ADR-0045 records this as an
intentional break. Clients send the cursor back unchanged, so they need only a
type change.

Migration `0031` adds the column. ADR-0022 and ADR-0028 still govern how timers
set it.

## Amends

- ADR-0097: the order and the cursor shape.

## History

- 2026-12-22: Accepted.
