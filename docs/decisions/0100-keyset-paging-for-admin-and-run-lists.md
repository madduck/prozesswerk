# ADR-0100: Keyset paging for user, group and run lists

- **Status:** Accepted
- **Specs:** `docs/api.md`
- **Date:** 2026-12-22

## Context

ADR-0097 moved the task lists to keyset paging. `GET /users`, `GET /groups` and
`GET /runs` still checked that the cursor row was in the list, and returned 422
when it was not. Normal use removes that row:

- a group is deleted between two pages (ADR-0084);
- a user's display name changes, so the cursor row moves;
- a run is archived (ADR-0087), or the reader loses access to it, so the run
  leaves the filtered query.

The client then cannot continue the list with that cursor.

## Decision

- Users sort by display name, then by ID. Groups sort by name, then by ID. Runs
  keep their order: latest activity first, then by ID.
- The cursor is an opaque string. It names the sort key and the ID of the last
  row on the page, as the task cursor does (ADR-0098). The server does not look
  the row up, so a row that has closed, moved or been archived is not an error.
- A cursor that does not parse returns 422. A well-formed cursor past the end
  returns an empty page.
- The cursor type changes from a UUID to a string on `GET /users`,
  `GET /groups` and `GET /runs`, and their `cursor` parameter follows. This
  breaks the additive-only rule of ADR-0045 on purpose, as ADR-0098 did for the
  task lists. Clients send the cursor back unchanged, so they need only a type
  change.

## Consequences

A 422 on these routes now means only a malformed cursor. Paging a list no longer
depends on the state of its last row.

A run's cursor holds the activity time of the last run on the page. A run that
gets new activity while a client pages therefore no longer moves the position,
which removes the repeated runs that the old lookup could return.

The cursor repeats data the page already shows, or data the reader can see on
that row: a display name, a group name, or a run's activity time. It adds no
access.

The Werkbank UI requests only the first page of users, groups and runs, so it
sends no cursor to these routes and the change does not affect it.

`docs/notes-to-future-self.md` no longer lists these routes as open.

## History

- 2026-12-22: Accepted.
