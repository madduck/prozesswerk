# ADR-0033: Designer modeler with bpmn-js

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Designers need to author definitions, and the subset is small and
validator-backed. A browser modeler gives that for little cost, and it fits the
rule that the engine provides tools rather than process-specific code.

## Decision

The Svelte application includes a bpmn-js modeler for authoring definitions. The
modeler validates with the same validator that deploy uses. The modeler is
engine tooling, not per-process UI code. This reverses the earlier non-goal of a
designer UI.

Each version is immutable (ADR-0014). The modeler opens the latest version, and
deploying creates the next one. Editing creates no version. Unfinished work
stays in the browser, and people can download it as a file and open it again.
The server stores no drafts.

The panel for a selected step is built in Svelte and shows only the fields the
engine accepts. Its code carries this comment:
`shortcut: covers only the elements and fields the engine accepts, switch to bpmn-js-properties-panel when standard BPMN fields are needed`.

## Consequences

Adds a frontend dependency. It needs the same approval as other runtime
dependencies under AGENTS.md. Diagrams and definitions use one format, so there
is no conversion step.

## History

- 2026-12-24: Built in Werkbank.
- 2026-12-24: The `bpmn-js` modeler is approved. Own panel instead of
  `bpmn-js-properties-panel`. No server drafts.
- 2026-12-13: Accepted.
