# ADR-0027: Buy first: build on SpiffWorkflow

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

No process or workflow tool we have evaluated does what we need. Pneumatic is too limited. Windmill is too rigid. Temporal is an execution engine, not a BPMN process tool. SpiffArena is priced beyond what we would pay. Camunda and Flowable have not been tried. The assumption that they are too heavy for us has not been verified. SpiffWorkflow implements BPMN, which is the standard we want.

## Decision

We buy first. We build on SpiffWorkflow (ADR-0015) and use it as the BPMN engine until it becomes too costly to work with. This decision is a safety net. If SpiffWorkflow appears too difficult, the decision is challenged rather than worked around indefinitely.

## Consequences

Workarounds around SpiffWorkflow are recorded with their cost. When a workaround exceeds a stated cost, this ADR is challenged: evaluate the fallback director, Camunda, Flowable or another option before continuing. The Camunda and Flowable assumption must be tested at that point.

## History

- 2026-12-13: Accepted.
