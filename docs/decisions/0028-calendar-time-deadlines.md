# ADR-0028: Calendar-time deadlines

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Stakeholders think in calendar time. Business-hours calendars are a much larger commitment, and implicit time zones or silent fallbacks produce plausible but wrong deadlines.

## Decision

Deadlines are calendar instants, stored as RFC 3339 timestamps with an explicit zone. Durations are ISO 8601. A zone must be a known IANA name. An unknown zone or an unparseable date is an error, never a default to UTC or midnight. Business-hours calendars are not supported.

## Consequences

Deadlines are simple to reason about and to display. Business-hours deadlines need a separate decision.

## History

- 2026-12-13: Accepted.
