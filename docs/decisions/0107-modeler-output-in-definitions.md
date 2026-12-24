# ADR-0107: Modeler output in definitions

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-24

## Context

The modeler (ADR-0033) saves the positions of steps and flows in a `BPMNDiagram`
element. It also writes `incoming` and `outgoing` references inside each step.
The parser refused all three, so no file saved by the modeler could be deployed.

## Decision

- `process.bpmn` may contain `BPMNDiagram` elements next to its process. Only
  the three BPMN diagram namespaces are allowed inside them.
- Steps may contain `incoming` and `outgoing` elements.
- The parser leaves all of these out of the document it returns. Checks and
  replay never see them. The `sourceRef` and `targetRef` of each sequence flow
  define the graph.
- The engine stores the file unchanged, so the modeler shows the same positions
  again.
- Everything else outside the subset is still refused.

## Consequences

Positions are part of the content hash (ADR-0014). Deploying a definition after
only moving a step creates a new version. Editing alone creates none.

A diagram that names missing steps, or references that disagree with the flows,
do not stop a deployment. The modeler may draw such a file badly, but it runs
correctly.

## History

- 2026-12-24: Accepted.
