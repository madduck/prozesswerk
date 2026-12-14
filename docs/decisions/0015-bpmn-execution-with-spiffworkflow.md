# ADR-0015: BPMN execution with SpiffWorkflow

- **Status:** Accepted, first task is a spike
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Executing BPMN correctly, including gateways and parallel joins, is hard. Writing our own director costs time, but SpiffWorkflow's own state model may not fit an event log.

## Decision

We build on SpiffWorkflow for parsing, the process graph and token semantics. Its default Python script engine is replaced with CEL. Every transition is recorded as an event, and SpiffWorkflow's serialised state may be kept only as a reproducible snapshot. Deployment rejects elements outside a seven-element subset. The first implementation task is a spike that runs three example definitions and checks gateway behaviour and replay. If the spike fails, a small director replaces SpiffWorkflow behind the same internal interface, and this ADR is superseded.

## Consequences

Our own code is limited to the script engine, the event recording and the subset validation.

## History

- 2026-12-13: Accepted.
