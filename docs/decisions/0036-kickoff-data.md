# ADR-0036: Kickoff data at run start

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Starting a process often needs input, such as who the first step is for. A first
step must always have someone to act, and some processes must not let the
starter choose that.

## Decision

The first step always has an actor. By default that is the starter. A definition
either exposes the first actor as a field of its start form, so the starter may
supply a person or group in kickoff data to override the default, or it
hardcodes the actor in the definition. The start form is validated on the
server, like any task form. If the first actor cannot be resolved at start time,
for example because a named person is inactive or a group is empty, the start
request fails with an error and no run is created. A first step is never parked.

## Consequences

Kickoff data is recorded in `RunStarted`, subject to the same redaction rules as
other data. Failing at start time means the caller learns about a bad actor
immediately, rather than the process stalling.

## History

- 2026-12-13: Accepted.
- 2026-12-13: First actor is always present. Resolution failure at start rejects
  the request rather than parking.
- 2026-12-13: Actor sources now use declared slots (ADR-0052).
- 2026-12-20: Implemented for checklists by ADR-0079. The first actor defaults
  to the declared slot, not the starter, because checklists accept only slot
  sources.
- 2026-12-22: The starter may be a step's actor (`source="starter"`), and a
  later actor may come from a field (ADR-0092). The first actor still has to
  resolve at start.
