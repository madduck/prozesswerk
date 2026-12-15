# ADR-0046: Session revocation endpoint

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/api.md`
- **Date:** 2026-12-13

## Context

A compromised account must be cut off quickly, and the cut must be auditable.
ADR-0008 kept revocation as a direct database update to avoid an endpoint with
no current need. Operators now need a fast, recorded way to end a user's
sessions, and a database update does not meet the audit rule of ADR-0043.

## Decision

Administrators can revoke a user's sessions through
`POST /users/{id}/sessions/revoke`, and through `prozesswerk sessions revoke`.
The action sets `revoked_at` on every open session of that user, and records a
`SessionRevoked` event in the system log with the administrator, the user, the
time and the reason. The reason is required. Revocation takes effect on the next
refresh, so access tokens already issued remain valid for at most 5 minutes
(ADR-0006).

Scope each idempotency key to the administrator and the revocation operation.
Serialise calls from the same administrator on the actor’s user row. Check
current group membership even on retries. Store the count and a digest of the
target ID and reason in the same transaction as the events. A retry must not
close sessions that started after the original request.

## Consequences

The endpoint is an additional surface, covered by tests, including the rule that
only `Administrators` may call it. The CLI and API stay in step under ADR-0012.
The system log holds the audit trail. ADR-0008 is superseded.

## History

- 2026-12-13: Accepted. Supersedes ADR-0008.
- 2026-12-15: Migration `0006` adds revocation receipts. Return 409 on
  conflicting reuse of a live key.
- 2026-12-15: Record one `SessionRevoked` event for each open session revoked.
  Repeating the operation on closed sessions records nothing.
