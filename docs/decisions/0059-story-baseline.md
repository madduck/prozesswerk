# ADR-0059: Temporary story baseline

- **Status:** Accepted
- **Specs:** `docs/testing.md`
- **Date:** 2026-12-15

## Context

The initial suite lacks tests for 48 active stories. Team sign-off has an
expected trace but needs an engine. A permanent failure hides new regressions.

## Decision

List the original 48 gaps in `tests/pending-stories.txt`. Remove an ID when its
first test lands or the story is withdrawn. Do not add entries. Keep the
existing team sign-off assertions and run them against the engine. Do not
exclude production code from coverage.

## Consequences

Development checks flag the backlog and fail on new gaps or stale entries.
Release checks reject outstanding gaps and skipped story tests. Remove the
baseline mechanism once all active stories have tests. Markers do not establish
that every acceptance criterion passes.

## History

- 2026-12-16: Enabled US-RUN-13 against PostgreSQL with both original snapshots
  intact.

- 2026-12-15: Accepted the temporary baseline for development only.
