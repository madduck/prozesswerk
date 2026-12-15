# ADR-0047: The engine knows no UI

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/auth.md`
- **Date:** 2026-12-13

## Context

There may be more than one user interface, and each interface owns its pages and
its URLs. Earlier drafts had the engine build task links such as `/t/<id>` and
redirect them to `/ui/tasks/<id>`. That couples the engine to one interface's
paths and makes a second interface harder to add.

## Decision

The engine exposes resources and an API. It never constructs a link into a UI.
The authentication chooser and local sign-in form are the only page it serves
(ADR-0005). They must work even when the process interface is unavailable.

- A task is identified by its id. The engine offers `GET /api/v1/tasks/{id}` for
  it. Nothing else about the task is a link.
- Notifications carry the task id, the run id, the step name and the deadline.
  Where an email needs a clickable link, the template takes a link template
  supplied by whoever deploys the interface, for example
  `https://ui.example/tasks/{task_id}`. The engine substitutes the id and does
  not know the path. The link template is configuration owned by the interface's
  deployer.
- Webhook payloads contain identifiers and the event payload, never interface
  links.
- `return_to` on login is a relative path, validated to stay on the same origin.
  That check is generic. The engine does not know what the path points to.
- Requests from an interface are authenticated like any other client (ADR-0001).
  The interface owns the mapping from a task to its page.

## Consequences

A second interface needs no engine change. The engine's routes are the same for
every client, which keeps the CLI and API rule (ADR-0012) simple. Emails need
one configured link template per deployment. A deployment with no interface can
omit the template, and emails then carry the task id and the step name only.

## History

- 2026-12-15: Allow the authentication chooser, not process pages.

- 2026-12-13: Accepted. Supersedes the step URL and redirect design in ADR-0019
  and `processes.md`.
- 2026-12-13: Revised. The link template is replaced by forwarding. The engine
  stores the interface's base URL and path templates, configured by the
  deployer, and exposes `/api/v1/ui/...`, which redirects to the configured
  interface. Emails link to the engine's address, so the interface can move
  without changing any email. The engine still serves no pages and knows only
  strings it was configured with.
- 2026-12-13: Forwarding withdrawn for now. The interface and its links belong
  to a separate interface spec. The engine builds no interface links, and emails
  carry no link until that spec decides.
