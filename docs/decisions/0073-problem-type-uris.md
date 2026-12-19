# ADR-0073: Problem type URIs

- **Status:** Accepted
- **Specs:** `docs/api.md`
- **Date:** 2026-12-19

## Context

ADR-0045 requires RFC 9457 problem details with a stable type for each error.
The engine sent `about:blank` for every error, and definition errors carried
their name in a separate `code` member. All 409 responses looked the same, so a
client could not tell a stale task revision from a reused `Idempotency-Key`. The
OpenAPI document declared almost no error responses.

## Decision

- An error with its own meaning has the type
  `https://prozesswerk.example/problems/<name>`. The URI identifies the problem
  and does not need to resolve. Names are stable API contract and stay in
  English.
- Errors that mean only their HTTP status keep `about:blank`, with the status
  phrase as `title`.
- Extra details are extension members, such as `fields`, `path` or `line`. There
  is no `code` member.
- Every `/api/v1` route declares the error statuses it returns as
  `application/problem+json`. A contract test checks this.

## Consequences

Clients branch on `type`. Clients that read `code` on definition errors must
read `type`. The host in the URIs is a reserved example name. Replace the base
with a real documentation URL before release, in one constant. Errors from
middleware, such as a missing request header or an oversized body, are not
declared per route.

## History

- 2026-12-19: Accepted.
