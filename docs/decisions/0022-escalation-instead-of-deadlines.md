# ADR-0022: Escalation instead of deadlines

- **Status:** Superseded by `0022-escalation-via-boundary-timers.md`
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

An open user task is not a failure. Designers still need a way to act when nobody responds.

## Decision

`pw:escalation` lists actions that fire once each at an offset from activation: notify, reassign, or route. A task with no escalation stays open, and nothing requires an administrator to act on it.

## Consequences

Deadline expiry is an escalation with a route, not a separate concept.

## History

- 2026-12-13: Accepted.
- 2026-12-15: Superseded. Its content was replaced by `0022-escalation-via-boundary-timers.md`. Two files shared this number by mistake; the old file is kept for history.
