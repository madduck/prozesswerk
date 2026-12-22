# ADR-0045: API conventions

- **Status:** Accepted
- **Specs:** `docs/api.md`
- **Date:** 2026-12-13

## Context

The API is the only way clients change state, and the CLI and UI are clients of
it (ADR-0012). Conventions that are decided per endpoint drift. They need to be
fixed once.

## Decision

- Paths are versioned: `/api/v1`. Within v1, changes are additive only. A
  breaking change starts `/api/v2`.
- Resources are plural nouns. Actions that change state are sub-resources with
  POST, for example `/runs/{id}/revert`.
- Ids are UUIDs.
- Errors are RFC 9457 problem details, served as `application/problem+json`.
  Each has a stable `type` slug and, for validation, a list of failing fields.
- Every POST that records an event requires an `Idempotency-Key` header. A
  repeated key returns the original result, not a second event.
- Browser requests that change state must send the custom header
  `X-Prozesswerk-Request: 1`. Cookies cannot send it cross-site, so this blocks
  cross-site form posts (ADR-0019).
- Lists are paged by an opaque cursor, returned as `next_cursor`. Offsets are
  not used.
- Times are RFC 3339 in UTC. Durations are ISO 8601.
- Responses for state changes return the resulting resource, including its
  `head_seq`.

Use `X-Prozesswerk-Session: cookie` to select browser login and refresh. Never
return tokens in a browser response body or accept a cookie as the source for a
bearer refresh. An explicit `Authorization` header takes precedence and must
validate even if a valid cookie is present.

## Consequences

Clients need one error model and one pagination model. The CLI maps one command
to one route, so the mapping is checkable. Idempotency keys are stored per user
and per route for a bounded period, which is a database table to design in the
next pass.

## History

- 2026-12-22: `GET /runs/{id}/tasks` paged with `limit` and `cursor`. It returns
  `next_cursor`, and the cursor is a task ID.
- 2026-12-22: `GET /runs/{id}/tasks` and `GET /tasks` page by keyset (ADR-0097).
  The cursor is the last task ID seen. A task that has closed is not an error,
  and 422 is returned only for a cursor that is not a UUID.
- 2026-12-22: Intentional break of the list cursor shape (ADR-0098).
  `GET /tasks` and `GET /runs/{id}/tasks` return `next_cursor` as an opaque
  string, not a UUID. This breaks the additive-only rule for v1 above, and the
  break is accepted on purpose. The Werkbank UI sends the cursor back unchanged,
  so it needs only a type change.
- 2026-12-22: The same intentional break applies to `GET /users`, `GET /groups`
  and `GET /runs` (ADR-0100).

- 2026-12-22: `GET /webhook-bindings` paged with `limit` and `cursor`. The
  cursor is a string, the last `process/name` of the page.

- 2026-12-16: Expose deployment diagnostics as structured problem fields. Name
  the unresolved slot rather than returning directory records or exception text.

- 2026-12-16: Checklist starts and submissions use UUID keys. Migration `0015`
  stores the original run view and request digest by caller, operation and key,
  in the same transaction as the events. The task ID is part of the digest.

- 2026-12-16: Definition uploads take a ZIP body and a UUID retry key. Migration
  `0013` links the designer and key to the immutable version until the receipt
  expires. Only new versions produce `DefinitionDeployed`.

- 2026-12-13: Accepted.
- 2026-12-15: Separate browser cookie transport from bearer token responses.
- 2026-12-15: Bound authentication bodies to 64 KiB before JSON decoding and
  require the request header on every authentication POST. Login, refresh and
  logout do not record process or system events and do not use response replay.
  Never cache token pairs for idempotency.
- 2026-12-13: Webhook secret rotation added with a 24-hour overlap. Idempotency
  keys stored with a retention period. `GET /notifications` added for
  administrators.
- 2026-12-13: Story check. Added replay, activations, definition summary, and
  filters on the queue list. Session revocation conflicts with ADR-0008 and is
  open.
- 2026-12-13: Idempotency key retention and its cleanup schedule are
  configurable (`CleanupConfig`), default 24 hours.
- 2026-12-19: Problem types are URIs, defined in ADR-0073.
