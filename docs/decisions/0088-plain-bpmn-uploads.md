# ADR-0088: Plain BPMN uploads

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/processes.md`
- **Date:** 2026-12-21

## Context

A checklist with no templates and no assets has one file, `process.bpmn`.
Designers still had to wrap it in a ZIP to deploy it. The wrapper adds a step
and holds nothing extra.

## Decision

`POST /api/v1/definitions` also accepts a plain BPMN body. The accepted media
types are `application/bpmn+xml`, `application/xml` and `text/xml`. The engine
wraps the body as `process.bpmn` in a bundle with no other files. The bundle
then goes through the same checks, size limit, Designers check, Idempotency-Key
handling and deduplication as a ZIP.

The bundle hash covers only the file paths and bytes (ADR-0048). A plain upload
and a ZIP holding only the same `process.bpmn` therefore have the same hash. If
that content is still the latest version, the second upload returns it
(ADR-0014).

The CLI sends a `.bpmn` file as a plain body and any other file as a ZIP.

## Consequences

A plain upload cannot carry `templates/` or `assets/`. Use a ZIP for those.

The 5 MiB limit (ADR-0048) applies to the wrapped archive. The ZIP container
adds about 130 bytes, so a plain file within that margin of 5 MiB is refused.
Files that compress well have more margin.

No new engine path is needed. Other media types, including ones with parameters
such as `charset`, stay refused with 415, as ZIP uploads already are.

## History

- 2026-12-24: The second upload returns the version only while it is the latest
  (ADR-0014).
- 2026-12-21: Accepted.
