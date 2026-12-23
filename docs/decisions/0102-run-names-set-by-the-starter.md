# ADR-0102: Run names set by the starter

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/processes.md`, `docs/data-model.md`,
  `docs/user-stories.md` (US-RUN-21)
- **Date:** 2026-12-23

## Context

Several runs of one process look the same in every list. Werkbank can label a
run only with its process name and start time. The starter needs to give a run a
name, and to change it while the run is open.

## Decision

A run has an optional name of 1 to 120 characters, which must contain a
non-space character. The starter may set it when starting the run (`name` in
`POST /runs`), and may change it at any time with `POST /runs/{id}/name`,
whatever the run's status. Only the starter may rename a run. Anyone else who
can see it, including an administrator, gets 403. Each change is recorded as
`RunRenamed`, with the new name in its payload. `RunStarted` records the first
name when one is given. The name is metadata, not form data, so it lives on the
run and in the event log, not in the separate data table (ADR-0024).

## Consequences

- Every name a run has stays in its event log. Replay ignores names.
- Names are visible to everyone who can see the run, including auditors, and
  they cannot be erased with form data. Do not put personal data in a name. The
  engine does not check this.
- Migration 0032 adds the column, a column grant for the application role, and
  the rename event to two check constraints. Its downgrade refuses while any run
  has a name or any rename is recorded (ADR-0099).
- Not built: renaming by an administrator, a name entered in a form, and unique
  names.

## History

- 2026-12-23: Accepted.
