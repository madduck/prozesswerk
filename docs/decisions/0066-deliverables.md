# ADR-0066: Share named fields, not whole runs

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/operations.md`
- **Date:** 2026-12-17

## Context

A person may need another person’s result without needing their private notes.
Permission to inspect a run or audit its events does not imply permission to
read the work itself.

## Decision

Let people read their own submissions. While an assignment waits, let its actor
read only named fields from earlier steps declared as inputs. After completion,
share only the fields explicitly marked for the starter or a named actor slot.
Resolve recipients against the pinned bindings and current active group
membership. Neither oversight nor ownership gives blanket access.

Check grants before querying the separate reader (ADR-0060). Match each record
to its run and submission sequence. Filter the response by field. The reader
needs its own database login. Do not use the runtime connection as a fallback.

## Consequences

A trusted designer controls onward sharing. A newly admitted group member can
receive an earlier run’s explicit group deliverable. A submitted field includes
its entire JSON value. To share part of an object, define separate fields. The
server process has access to both credentials. Role separation alone cannot
protect against a compromised server.

## History

- 2026-12-17: Accepted for single-submission checklists.
- 2026-12-22: The response also names each visible step (ADR-0101).
- 2026-12-25: Amended by ADR-0111. An input may also name a start form field.
- 2026-12-25: A visible run with no grant returns 200 with empty steps. Only a
  run the caller cannot see returns 404 (ADR-0074, ADR-0106).
