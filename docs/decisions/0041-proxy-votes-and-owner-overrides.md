# ADR-0041: Proxy votes and owner overrides

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

The process owner sometimes needs to act for an actor who is unavailable, for
example on holiday, who gives their decision by phone. The owner also sometimes
needs to advance a step that has not reached quorum. Both are powerful, so both
must be explicit and attributable.

## Decision

Proxy voting is allowed only where the step declares `pw:proxy` (default not
allowed). Only the process owner may cast a proxy vote, and only for an actor in
the open round who has not yet voted. A proxy vote is a `TaskSubmitted` event
with `submitted_by` set to the owner, `on_behalf_of` set to the actor, a
required reason, and a source of `proxy`. It counts toward quorum as the actor's
own vote would. The actor is notified of the vote. Once a vote exists for an
actor in a round, they cannot vote again in that round. Overrides:
`pw:advance belowQuorum` (default `false`) lets the process owner close a round
without quorum, giving the `forced` outcome. The owner may do this only where
the step allows it.

## Consequences

Every proxy vote names both the owner and the actor, so audit shows who decided
and who recorded it. Delegation, where an actor pre-assigns a deputy, is a
better long-term answer and is deferred (see notes). Forced advance is a new
outcome, added to the closed vocabulary (ADR-0029).

## History

- 2026-12-16: Use the shared submission event for proxy votes (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: Per-step option `pw:proxy ownerAsActor` (default `forbid`). A
  proxy for the owner's own task is refused unless the step allows it.
