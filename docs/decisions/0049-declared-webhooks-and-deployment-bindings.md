# ADR-0049: Declared webhooks and deployment bindings

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`
- **Date:** 2026-12-13

## Context

Webhooks were created through the API and scoped by definition. Putting a URL
and a secret in a definition would force a new version whenever a receiver moves
or a secret rotates, and running runs would keep sending to the old address.
Anyone able to subscribe could also receive events from processes they should
not see.

## Decision

Rule: **what is versioned with the process is what the process does; where it
goes is deployment configuration.**

- A definition declares named webhooks, each with a name and the event types it
  receives. Declarations are part of the bundle and versioned with it.
- A deployment binds each declared name to an endpoint: a URL, a secret, and an
  auth mode (`hmac` by default, or `bearer`, ADR-0023). Bindings are set through
  the API or CLI and can change at any time without a new version.
- A binding is keyed by process name and webhook name, so it applies to every
  version of the process, including runs already in progress. Delivery looks the
  binding up at send time.
- A declared webhook with no binding records each matching event as a
  notification with reason `unbound`. The gap is visible rather than silent.
- System webhooks (ADR-0043 events) remain administrator-created subscriptions.

## Consequences

Moving a receiver or rotating a secret needs no new process version. A process
can only reach endpoints its deployment has bound, and an event from one process
cannot reach another process's webhook. Declared names are the contract between
designer and deployer.

## History

- 2026-12-13: Accepted. Supersedes process-scoped webhook subscriptions in
  ADR-0023 and `processes.md`.
- 2026-12-22: The declaration syntax, the binding API and the first delivery
  slice are recorded in ADR-0093.
- 2026-12-22: Binding routes need the secrets ring (ADR-0096), not the identity
  provider settings.
- 2026-12-25: ADR-0112 replaces the binding with a webhook that definitions can
  share. The rule that a bundle holds no address still stands.
