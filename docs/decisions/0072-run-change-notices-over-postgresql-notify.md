# ADR-0072: Run change notices over PostgreSQL NOTIFY

- **Status:** Accepted. The oversight clause is amended by ADR-0091.
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/operations.md`
- **Date:** 2026-12-19

## Context

Clients poll to see changes to runs. ADR-0026 chose WebSockets for live updates
but did not say how changes reach a socket. Events are recorded by the API
process and by the worker process, so a notice must cross processes. A notice
must not reveal a run to someone who cannot take part in it.

## Decision

- One WebSocket, `/api/v1/updates`, carries notices for every run the caller
  takes part in. There are no subscriptions per run.
- A notice holds only the run ID and its new `head_seq`. The client reads the
  run again over HTTP. No form values, names or deliverables go over the socket.
- Each recorded event calls `pg_notify` in its own transaction. PostgreSQL sends
  the notice only when the transaction commits.
- Each socket listens on its own database connection. The server accepts the
  socket only after the listener is ready.
- Before it sends a notice, the server checks in the database that the caller
  started the run or is or was one of its actors. Membership of `Administrators`
  or `Auditors` does not add notices.
- `pwk runs watch` prints the notices. It uses the `websockets` package, which
  is a declared runtime dependency for this reason. The server already had it
  through `uvicorn[standard]`. The command refreshes its token under the
  credential lock, then releases the lock while it listens.
- Notices are not stored. After every connect, the client reads everything it
  shows again. If the listener loses its connection, the server closes the
  socket with code `1012`, and the client reconnects.

Alternatives rejected: an in-process broker misses the worker's events. Polling
the event table from the API costs a steady query load and adds delay. Streaming
data over the socket needs a second permission path.

## Consequences

Clients see changes within moments and keep polling only as a fallback. Each
open socket holds one database connection, which limits the number of sockets. A
shared listener is the next step when that limit matters. A revoked session
keeps its socket until the access token expires, within the accepted staleness
bound. Oversight users who want notices for every run must poll until a separate
stream exists.

## History

- 2026-12-19: Accepted.
- 2026-12-22: Oversight clause amended by ADR-0091: auditors and administrators
  get notices for every run.
- 2026-12-24: Amended by ADR-0106: a user declared for a step that is still
  ahead also gets notices for the run.
- 2026-12-25: The server frees a socket's database connection as soon as the
  client closes it, and open sockets no longer delay a server stop. Before, both
  waited for the next notice or for the token to expire.
