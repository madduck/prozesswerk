# ADR-0128: Archiving processes

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/data-model.md`, `docs/processes.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-27

## Context

Processes that are no longer used, such as experiments, stay in the list and can
still be started. Administrators asked to delete them. Definitions are immutable
(ADR-0014), runs and events refer to them, and the event log is append-only
(ADR-0013). Deleting a process would break the history of its runs.

## Decision

- Hide the process instead of deleting it, as ADR-0087 does for runs.
- `POST /api/v1/definitions/archive` takes `name` and archives the process in
  all its versions. A name can contain `/`, so it is in the body and not in the
  path. Only administrators may call it. An unknown name returns 404.
- The table `archived_process` holds the names of archived processes. The
  `definition` rows do not change. Migration `0046` adds the table.
- `GET /api/v1/definitions` leaves out archived processes. `?archived=true`
  lists only them, for the same readers.
- Starting a run of an archived process returns 409 `process_archived`. Runs in
  progress continue. Every version can still be read by its ID.
- Deploying the process again restores it, for anyone who may deploy. Content
  that matches the latest version returns that version. Other content becomes
  the next version. A retry with a live idempotency key returns the first result
  and restores nothing.
- The system log records `ProcessArchived` and `ProcessRestored`, with the actor
  and the name. Archiving an archived process changes and records nothing, so
  the request needs no idempotency key.

## Consequences

A mistake is easy to undo, and nothing is lost. Nothing is erased either: form
values and names stay in the database (ADR-0024).

The name stays taken. `base=none` still returns `process_exists` (ADR-0108), and
a group that the process names cannot be deleted (ADR-0084). The webhook lists
still show the process, because its runs can still be in progress and it can be
restored (ADR-0112).

A designer can restore a process that an administrator archived. The system log
shows who did it.

## History

- 2026-12-27: Accepted.
