# ADR-0022: Escalation via boundary timer events

- **Status:** Accepted. The strategies are in ADR-0131.
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

An open user task is not a failure, but designers need a way to act when nobody
responds. BPMN already defines boundary timer events for this, and a validated
subset can include them. A custom deadline element would duplicate a standard.

## Decision

Deadlines are BPMN boundary timer events attached to a user task. The duration
is ISO 8601, measured from activation, and the deadline is calendar time
(ADR-0028). Each boundary timer carries escalation strategies through
`pw:escalation`. A strategy fires once, when its timer does, and records
`EscalationFired`. The strategy catalogue is not yet defined. Strategies named
so far include assigning a person, assigning a group, notifying, and routing to
a flow. A task without a boundary timer stays open, and nothing requires an
administrator to act on it.

## Consequences

Designers and tools read deadlines from the standard element. The subset gains
`boundaryEvent` (timer only). Adding a strategy, or allowing several strategies
per timer, requires a History line here.

## History

- 2026-12-13: Accepted.
- 2026-12-13: Moved deadlines from a custom element on the task to boundary
  timer events. Strategy catalogue pending.
- 2026-12-22: The first strategies are closing the round and reassigning to a
  person or group. Closing the round uses the outcome rules of ADR-0040: quorum
  reached gives `ok`, otherwise `expired`. Reassigning uses the rules of
  ADR-0043. An escalation always fires its webhook if one is configured for that
  event. Nothing else about webhooks changes. Not built.
- 2026-12-27: ADR-0131 builds handing over and ending the step. A timer may have
  several strategies, which apply one after another.
