# ADR-0051: Process vocabulary

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`
- **Date:** 2026-12-13

## Context

The engine should not hard-code the words people see. Different teams say
"approve", "sign off", "complete" or "submit", and each process should use its
own language. The engine needs fixed behaviour, though: task completion, routing
by outcome and, for decisions, voting rules.

## Decision

Two vocabularies:

- **Engine vocabulary** is the fixed set of behaviours and outcomes the engine
  implements. Its codes are short, language-neutral identifiers and are part of
  the API contract. Choices: `count` (records completion or counts toward voting
  quorum), `note` (recorded, changes nothing), `veto` (vetoes the round).
  Outcomes: `ok`, `veto`, `expired`, `forced`, and for services `ok` and
  `exhausted`. Event type names are also engine vocabulary.
- **Process vocabulary** is everything a person reads: action labels, choice
  labels, outcome labels, titles, email text, and labels in logs and interfaces.
  It is declared in the process bundle.

A user task declares its action label. A voting step also declares its voting
choices. The engine uses only the codes; the bundle supplies the words.

## Consequences

A process can say "sign off" or "submit" without the engine knowing either word.
Engine codes stay stable across processes, so the same routing and reporting
work everywhere. Labels are the bundle's responsibility, which is a prerequisite
for translation later. Earlier records used `approve`, `disagree`, `block`,
`approved`, `rejected`, `timed_out` and `succeeded` in code; these were renamed
to the codes above. Event type names are unchanged.

## History

- 2026-12-16: Task list and detail responses carry the step name and both action
  labels from the pinned definition. The engine supplies no fallback text.

- 2026-12-16: Separate ordinary actions from voting choices (ADR-0062).

- 2026-12-13: Accepted. Renamed engine codes as above.
- 2026-12-13: Confirmed. The API stays in English, including engine codes and
  event type names. Only process-supplied text is localised, later.
