# ADR-0033: Designer modeler with bpmn-js

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Designers need to author definitions, and the subset is small and validator-backed. A browser modeler gives that for little cost, and it fits the rule that the engine provides tools rather than process-specific code.

## Decision

The Svelte application includes a bpmn-js modeler for authoring definitions. The modeler validates with the same validator that deploy uses. The modeler is engine tooling, not per-process UI code. This reverses the earlier non-goal of a designer UI.

## Consequences

Adds a frontend dependency. It needs the same approval as other runtime dependencies under AGENTS.md. Diagrams and definitions use one format, so there is no conversion step.

## History

- 2026-12-13: Accepted.
