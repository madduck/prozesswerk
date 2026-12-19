# ADR-0026: Svelte UI with live updates over WebSockets

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Users need current task state without refreshing, and the UI must not need code
for each process.

## Decision

The UI is a Svelte 5 application. It renders forms from the JSON Schema carried
by the task. Live changes reach it over WebSockets, authenticated as described
in ADR-0001 and ADR-0006.

## Consequences

Process-specific UI code is not permitted.

## History

- 2026-12-13: Accepted.
- 2026-12-13: The Svelte application is one interface among possibly several. It
  consumes the API only, and owns its own routes (ADR-0047).
- 2026-12-19: Run change notices and their transport are decided in ADR-0072.
