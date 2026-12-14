# ADR-0050: Notification retention

- **Status:** Accepted
- **Specs:** `docs/data-model.md`, `docs/api.md`
- **Date:** 2026-12-13

## Context

Notification rows hold no message content, but they record what was sent, to whom, and whether it arrived. That is useful for audit and for debugging delivery. They also grow without bound. Retention must be a choice an administrator can make at any time, not a fixed schedule built into the engine.

## Decision

Notification rows are kept until an administrator prunes them. Pruning takes an age, is a dry run unless confirmed, deletes only rows that are no longer pending, and records a `NotificationsPruned` system event with the count, the age and the administrator. Pruning never touches the event log. Pending notifications are never pruned.

## Consequences

Delivery history is available for as long as an administrator wants it, and removing it is always deliberate and recorded. A pruned notification leaves its event in the run's log, so the run's history stays complete.

## History

- 2026-12-13: Accepted.
