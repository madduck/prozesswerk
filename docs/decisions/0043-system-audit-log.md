# ADR-0043: System audit log

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/auth.md`
- **Date:** 2026-12-13

## Context

The event log is per run. Several important actions belong to no run: deploying
a definition, bootstrapping an administrator, changing group membership,
revoking sessions, and pruning queue rows. Without a record, these changes leave
no trace.

## Decision

A separate append-only `system_event` table records these actions. Each row has
a type, the actor's identity, the time, a payload with the subject and the
reason where one is given, and a schema version. Its application role has no
update or delete rights, as for the run event log. Recorded actions include:
`DefinitionDeployed`, `AdminBootstrapped`, `LocalUserCreated`, `GroupCreated`,
`MembershipAdded`, `MembershipRemoved` (local source only), `SessionRevoked`,
`UserDeactivated`, `PasswordChanged`, `QueuePruned`, `DataRedacted`, and
`NotificationsPruned`.

Reads of the system log need the `Administrators` group. Its payloads contain no
form data.

Page by descending UTC event time, breaking ties by descending UUID. Use the
last immutable event ID as the opaque cursor. Look up its position after
checking current administrator membership. A newer event does not shift the next
page. This is a live list, not a transaction snapshot.

## Consequences

Every privileged action leaves a record, including the manual steps of ADR-0009
and ADR-0034. The system log is a second append-only table to migrate and back
up.

## History

- 2026-12-17: Migration `0016` records account and group creation and
  distinguishes local grants from removals (ADR-0067).

- 2026-12-15: Add administrator reads and the pagination index in migration
  `0010`.

- 2026-12-13: Accepted.
- 2026-12-13: `DataRedacted` added to the recorded actions.
- 2026-12-13: `NotificationsPruned` added (ADR-0050).
- 2026-12-15: Migration `0003` introduces the table and `AdminBootstrapped`. Add
  each remaining event code with its feature (ADR-0031). The runtime login can
  append but cannot alter records (ADR-0060).
- 2026-12-20: `UserDeactivated` added with account deactivation (ADR-0077).
- 2026-12-20: `PasswordChanged` added with local password changes (ADR-0078).
- 2026-12-21: `UserReactivated` added with account reactivation (ADR-0085).
- 2026-12-21: `DisplayNameChanged` added with display name changes (ADR-0086).
- 2026-12-25: `WebhookCreated`, `WebhookChanged` and `WebhookDeleted` added
  (ADR-0112).
