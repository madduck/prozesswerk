# ADR-0042: Unknown outcome of a service call

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

A successful call can still leave no recorded result: the process may crash between the call and the commit, or the database may be unavailable at that moment. The external effect may have happened. We do not trust external services to report honestly or to deduplicate reliably, so re-calling under the same key is not proof that nothing was done twice.

## Decision

Before each call, the engine records `ServiceAttemptStarted` with the attempt number and idempotency key. If the engine finds an attempt that has started but has no recorded outcome, the outcome is unknown. The engine never re-calls the tool automatically for an unknown outcome. The run parks with reason `OutcomeUnknown`.

A reconciliation task is created for the actor named by the step, or for the starter if none is named. That actor confirms the outcome. They either supply the result, which completes the step, or confirm that the call failed, which allows a new attempt under a new activation and key. The actor's decision is recorded as an event. This is the only case where a person must act on a service task, and it is an exception to the rule that the engine never requires administrator action.

## Consequences

Nothing is repeated on the strength of a key alone. A rare crash costs a human decision rather than risking a duplicate effect. Designers who want unattended recovery for a step must make the tool itself safe to re-run and mark the step accordingly; this is a later decision.

## History

- 2026-12-13: Accepted.
