# ADR-0097: Keyset paging for task lists

- **Status:** Accepted
- **Specs:** `docs/api.md`
- **Date:** 2026-12-22

## Context

`GET /runs/{id}/tasks` and `GET /tasks` checked that the cursor task was still
in the list before they paged after it. A task leaves the open list when someone
submits it. A client could therefore read a page, then get 422 for the next one.
Paging a busy run failed in exactly that way.

## Decision

Both routes page by keyset. The cursor is the last task ID the client saw. The
server returns the next tasks with a larger ID, in ascending ID order, which is
the order these lists already use. The cursor marks a position in a fixed sort
order, not a row that must still exist. The server does not look the cursor up,
so a closed task, or any valid UUID, is accepted. A cursor that is not a UUID
returns 422.

ADR-0098 amends this decision. The order is now by deadline, then by when the
step opened, then by task ID, and the cursor is an opaque string that names that
position. The rest stands: the server does not look the cursor up, and a cursor
that does not parse returns 422.

## Consequences

A client can page through a run while people submit its tasks. The 422 response
now means only an invalid cursor. Dropping the 422 for a valid but unknown
cursor is a change that ADR-0045 does not name, because it narrows an error and
adds no field. We judge it compatible, since a client gains nothing from a 422
for a well-formed cursor. This is flagged for review.

The other paged lists still check the cursor row. Runs, groups and users cannot
page by ID alone, because their sort keys are not the ID. Runs sort by last
activity, which changes, and groups and users sort by name. Changing them needs
a design choice, so `docs/notes-to-future-self.md` records them as open.

## History

- 2026-12-22: Accepted.
- 2026-12-22: Amended by ADR-0098: the order and the cursor shape.
- 2026-12-22: Users, groups and runs page by keyset too, with the same kind of
  cursor. This is an intentional break (ADR-0100).
