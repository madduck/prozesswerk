# ADR-0137: The process XML is readable by every signed-in user

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-29

## Context

Werkbank draws the process diagram on the run and task pages, for everyone who
can open them. It needs the BPMN, which bpmn-js renders. ADR-0084 limited
`GET /api/v1/definitions/{id}/xml` to designers and administrators, so other
participants got 403 and could not see the diagram.

## Decision

- `GET /api/v1/definitions/{id}/xml` accepts any authenticated user, like the
  definition list and detail. The response is unchanged: `application/xml`,
  `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- The bundle stays with designers and administrators (ADR-0084). It holds the
  email templates and assets, which the XML does not.

## Consequences

The BPMN holds the steps, their declarations and their forms. The definition
detail already shows the start rule and participants to every user (ADR-0110),
and runs show the forms of their steps. Nothing in the BPMN is new to a
participant, but a reader now sees the whole process, including steps they
never take part in.

The XML route no longer returns 403. Unknown definitions still return 404.

## History

- 2026-12-29: Accepted.
