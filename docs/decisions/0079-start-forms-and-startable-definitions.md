# ADR-0079: Start forms and startable definitions

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/processes.md`, `docs/data-model.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-20

## Context

Starting a run takes only a definition ID. Kickoff data, which ADR-0036 defines,
has no route, no storage and no check. Callers also have no way to ask which
definitions they may start, so a client must try each one and read 403.

## Decision

A start form is a checked JSON object schema on the start event, written as
`pw:startForm`. It follows the rules of task forms: an object schema, bounded
strings and arrays, and no external references. Only the start event may carry
one.

If the start form declares `first_participant`, the field must be a string whose
`enum` lists only declared participants (ADR-0052). The start event must lead
directly to a user task. The chosen participant replaces that task's declared
participant for the first activation. Without the field, the first step keeps
its declared participant.

`POST /runs` accepts an optional `kickoff` object. The server validates it with
the same validator as task submissions. A definition with no start form refuses
any kickoff key. Accepted values are stored as one data record of kind
`kickoff`, and `run.kickoff_ref` points to it. The `RunStarted` event records
the reference, not the values. The start response does not echo the values.

`GET /definitions?startable=true` lists only the latest version of each name
that the caller may start. `start` and this filter use one clause, `startable`,
so the two cannot disagree. The start rule still returns 403, and a superseded
version still returns 409.

`DefinitionView` gains `start_form`. Any authenticated user may read it, as they
may read the rest of the definition.

Migration `0019` adds the `kickoff` record kind and `run.kickoff_ref`. The
migration grants the application role `UPDATE` on `kickoff_ref` alone, because
the record needs the run row first and the run row needs the record ID.

## Consequences

Kickoff values can choose the first actor, and only from declared participants,
so ADR-0052 still limits who can be reached. Malformed start forms fail at
deployment, and a bad first actor fails the start before any run exists.

The first step defaults to its declared participant, not to the starter as
ADR-0036 says. Checklists accept only participant actor sources (`checklist.py`
rejects `starter` and `previous`), so a starter default needs a separate
decision.

A process whose start event leads to a gateway cannot offer `first_participant`.
Processes can still use a start form for other fields.

## History

- 2026-12-25: Amended by ADR-0111. Later steps may read declared start values.
- 2026-12-25: Amended by ADR-0110. A start form may pick people, and a step may
  take its actor from it.
- 2026-12-20: Accepted. Implements the kickoff part of ADR-0036 for checklists.
  The starter default is not implemented.
- 2026-12-22: The starter may be a step's actor through `source="starter"`,
  which revisits the deferral (ADR-0092).
