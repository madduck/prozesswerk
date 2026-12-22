# ADR-0099: Downgrades are for development and tests

- **Status:** Accepted
- **Specs:** `docs/operations.md`, `docs/testing.md`
- **Date:** 2026-12-22

## Context

Every migration defines `downgrade()`. The operations spec said production is
forward-only and that a rollback is a restore from backup. Several downgrades
still dropped engine-written data without any check: identities, the system log,
sessions, provider credentials, definitions, webhook bindings and activation
deadlines. Run against a database with data, they would erase the audit trail
and the credentials that the append-only rules protect (ADR-0013, ADR-0060).

Migrations 0023 and 0025 to 0026 already refuse to discard data (ADR-0085,
ADR-0087). The other data-dropping downgrades should do the same.

## Decision

- Downgrades exist for development and tests. Production is forward-only. A
  production rollback is a restore from backup.
- A downgrade that would drop data written by the engine refuses while that data
  exists. It raises an error inside the migration transaction, so the schema
  stays unchanged. Each refusal has a test that also checks the schema.
- A downgrade may run when it drops only an empty structure, derived data that
  events or a stored bundle can rebuild, transient state, or a reversible
  rename. Transient state covers expiring idempotency receipts, login counters,
  and unfinished login requests.
- Edits to existing downgrades are allowed here, because no revision has run in
  production yet. Once a revision has run in production, its downgrade must not
  change without a new decision.

### Guarded downgrades

| Migration                   | What the downgrade drops                      | Guard                                         |
| --------------------------- | --------------------------------------------- | --------------------------------------------- |
| 0002                        | Users and groups, except the seeded group     | Refuses while a user or another group exists  |
| 0003                        | System log (`system_event`)                   | Refuses while any event exists                |
| 0004                        | Sessions and spent refresh digests            | Refuses while any session or digest exists    |
| 0007                        | Encrypted provider credentials                | Refuses while any credential exists           |
| 0012                        | Deployed definitions and their bundle records | Refuses while any definition exists           |
| 0014                        | Runs, events, activations, tasks, form values | Refuses while any run exists                  |
| 0019                        | Kickoff form values and `run.kickoff_ref`     | Refuses while a kickoff record exists         |
| 0021                        | Proxy submission reasons                      | Refuses while a proxy submission exists       |
| 0022                        | `GroupDeleted` events                         | Refuses while such an event exists            |
| 0023                        | `UserReactivated` events                      | Constraint refuses while such an event exists |
| 0024                        | `DisplayNameChanged` events                   | Constraint refuses while such an event exists |
| 0025                        | Cancelled runs and `RunCancelled` events      | Refuses while either exists (ADR-0087)        |
| 0026                        | Archived runs and `RunArchived` events        | Refuses while either exists (ADR-0087)        |
| 0029                        | Voting closures (`close_reason = quorum`)     | Refuses while any closure exists              |
| 0030                        | Notification history                          | Refuses while any notification exists         |
| 0030                        | Webhook bindings and their sealed secrets     | Refuses while any binding exists              |
| 0031                        | Activation deadlines                          | Refuses while any deadline is set             |
| 0013, 0015–0018, 0027, 0028 | Event and activation rule narrowing           | Constraint refuses while such rows exist      |

Migrations 0023 and 0024 keep only the constraint check. Their tests pin the
`IntegrityError` for the constraint name, so an explicit check would change that
error.

### Downgrades that may run

- Migration 0001 drops nothing. Migration 0011 only revokes a grant.
- Migration 0010: an index. Migrations 0005, 0006, 0008, 0009, 0013 and 0015:
  login counters, unfinished logins, and expiring receipts
  (`revocation_receipt`, `deployment_receipt`, `command_receipt`). A retry after
  a downgrade may run the command again.
- Migration 0020: a rename, and a one-to-one value swap for `actor_source`.
- Migration 0028: `run_participant`, which events rebuild (ADR-0013).
- Migration 0030: `definition_declared_webhook`, which the stored bundle
  rebuilds, and the job queue, which only holds hints. Notifications and
  bindings are guarded above.

## Consequences

A refused downgrade leaves the database as it was. A developer who wants to go
back past a guarded revision must delete the stored rows first. That is
deliberate, and each guard has a test for both branches.

Production has no reverse path inside the database. A bad release is rolled back
by restoring the backup taken before the upgrade (`docs/operations.md`, Upgrade
order).

The guard list is code, not a configuration. If a new migration drops data, its
downgrade needs a guard and a test in the same change.

## History

- 2026-12-22: Accepted. Guards added to migrations 0002, 0003, 0004, 0007, 0012,
  0030 and 0031.
