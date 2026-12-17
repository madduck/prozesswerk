# ADR-0019: Step URLs and task access

- **Status:** Partly superseded by ADR-0047 (the step URL is no longer built by
  the engine)
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Links sent to actors are easily forwarded or leaked. A link that grants access
is a credential, and credentials need revoking.

## Decision

A task URL carries a random id, not a token. Following it requires login, and
access is checked at each request against the current activation’s actors. Use a
relative `return_to` or a trusted browser origin (ADR-0064). Submission carries
the form version and an idempotency key. The task API accepts only JSON with a
custom header.

## Consequences

Reassignment takes effect on the next request, so links never need revoking. A
leaked link gives only a login prompt.

## History

- 2026-12-17: Allow configured HTTPS browser destinations (ADR-0064).

- 2026-12-16: Access checks apply to all tasks, including those without a vote
  (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: The engine no longer builds `/t/<id>` links or redirects.
  Interfaces own the mapping from a task to its page (ADR-0047). Access is still
  checked on every request.
