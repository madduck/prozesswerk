# ADR-0015: BPMN execution with SpiffWorkflow

- **Status:** Accepted, CEL and replay probes passed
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

Inspect the XML with Python’s Expat parser before workflow parsing. Reject
DOCTYPE declarations before reading any entity definitions. Check namespaces and
parents as well as local names. Keep source locations for diagnostics.
SpiffWorkflow must receive a graph built from checked content, never the
original upload. This structural check does not validate `pw:` semantics.

Validate an acyclic graph with one start and at least one end. Interpret the
user task attachment as a boundary timer’s predecessor for reachability and
cycle checks. Require a default on an exclusive split, not on a merge with a
single outgoing flow. Check topology independently of route expressions.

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

`tests/unit/test_spiff_quorum.py` checks a fourth definition. Three instances
start together. Recorded quorum results close the round after one, two or three
completions. SpiffWorkflow cancels only the outstanding instances. This test
uses native multi-instance XML inside the probe. It does not extend the public
BPMN subset or test how the engine maps actors to instances.

`tests/unit/test_cel_replay.py` repeats all four graphs with a typed CEL adapter
and rebuilds each prefix from recorded results alone. Both exclusive branches
and both parallel completion orders pass. The multi-instance graph uses CEL for
cardinality and completion at one, two or three votes. Use `task_spec.bpmn_id`
for the step identifier. SpiffWorkflow calls each child `vote [child]`, not
`vote`. Children share the same BPMN ID, so actor and activation IDs must still
come from the engine. The team example has no condition expressions. This probe
does not validate uploaded CEL, assign actors or demonstrate durable event
replay.

## History

- 2026-12-16: The checklist adapter rebuilds the checked topology for
  SpiffWorkflow. It replays completed step IDs in order, rejects steps that were
  not ready and returns the ready IDs in lexical order. This checks control
  flow, not the contents of the event log.

- 2026-12-15: All four CEL and prefix replay probes passed with SpiffWorkflow
  3.2.0.

- 2026-12-15: Specify graph validation and clarify defaults on exclusive merges.

- 2026-12-15: Add a non-executing XML boundary before semantic validation.

- 2026-12-13: Accepted.
- 2026-12-14: Kept SpiffWorkflow after the gateway and replay spike.
- 2026-12-14: Verified cancellation of outstanding parallel instances.
