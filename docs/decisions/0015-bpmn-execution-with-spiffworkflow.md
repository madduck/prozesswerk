# ADR-0015: BPMN execution with SpiffWorkflow

- **Status:** Accepted, gateway and replay spike passed
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Executing BPMN correctly, including gateways and parallel joins, is hard.
Writing our own director costs time, but SpiffWorkflow's own state model may not
fit an event log.

## Decision

We build on SpiffWorkflow for parsing, the process graph and token semantics.
Its default Python script engine is replaced with CEL. Every transition is
recorded as an event, and SpiffWorkflow's serialised state may be kept only as a
reproducible snapshot. Deployment rejects elements outside a seven-element
subset. The first implementation task is a spike that runs three example
definitions and checks gateway behaviour and replay. If the spike fails, a small
director replaces SpiffWorkflow behind the same internal interface, and this ADR
is superseded.

## Consequences

Our own code is limited to the script engine, the event recording and the subset
validation.

## Spike result

SpiffWorkflow 3.2.0 passed the three definitions in
`tests/unit/test_spiffworkflow.py`. Team sign-off waits for both tasks in either
order. The exclusive gateway picks the matching branch or the default. A
parallel join also waits for the selected branch when the other branch finishes
first.

A fresh parser and workflow reproduced the ready tasks and completion state from
step completions and recorded routing decisions. Replay uses BPMN step names,
not SpiffWorkflow task UUIDs. The test supplies decisions through
`script_engine`. It does not evaluate CEL, validate bundles or rebuild the
application database. The test covers single activations. Repeated activations
need their own identity.

## History

- 2026-12-13: Accepted.
- 2026-12-14: Kept SpiffWorkflow after the gateway and replay spike.
