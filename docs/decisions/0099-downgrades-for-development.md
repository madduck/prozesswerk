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

Transient tables (login counters, login requests, device logins and retry
receipts) were first judged safe to drop, because they expire. That judgement
was wrong for rows that still decide an outcome: a counter locks an account, a
login request can still be completed, and a receipt decides whether a retried
command runs again.

## Decision

- Downgrades exist for development and tests. Production is forward-only. A
  production rollback is a restore from backup.
- A downgrade that would drop data written by the engine refuses while that data
  exists. It raises an error inside the migration transaction, so the schema
  stays unchanged. Each refusal has a test that also checks the schema.
- A downgrade may run when it drops only an empty structure, a cache that events
  or a stored bundle rebuild, or a reversible rename, value swap or index.
- Any other table refuses while it holds rows. This covers transient tables too,
  because a row can still decide an outcome before it expires (see the
  judgements below).
- Edits to existing downgrades are allowed here, because no revision has run in
  production yet. Once a revision has run in production, its downgrade must not
  change without a new decision.

### Guarded downgrades

| Migration                               | What the downgrade drops                       | Guard                                           |
| --------------------------------------- | ---------------------------------------------- | ----------------------------------------------- |
| 0002                                    | Users and groups, except the seeded group      | Refuses while a user or another group exists    |
| 0003                                    | System log (`system_event`)                    | Refuses while any event exists                  |
| 0004                                    | Sessions and spent refresh digests             | Refuses while any session or digest exists      |
| 0005                                    | Login failure counters (`login_failures`)      | Refuses while any counter exists                |
| 0006                                    | Revocation receipts                            | Refuses while any receipt exists                |
| 0007                                    | Encrypted provider credentials                 | Refuses while any credential exists             |
| 0008                                    | Unfinished login attempts                      | Refuses while any attempt exists                |
| 0009                                    | Unfinished device logins                       | Refuses while any device grant exists           |
| 0012                                    | Deployed definitions and their bundle records  | Refuses while any definition exists             |
| 0013                                    | Deployment receipts                            | Refuses while any receipt exists                |
| 0014                                    | Runs, events, activations, tasks, form values  | Refuses while any run exists                    |
| 0015                                    | Command receipts                               | Refuses while any receipt exists                |
| 0019                                    | Kickoff form values and `run.kickoff_ref`      | Refuses while a kickoff record exists           |
| 0021                                    | Proxy submission reasons                       | Refuses while a proxy submission exists         |
| 0022                                    | `GroupDeleted` events                          | Refuses while such an event exists              |
| 0023                                    | `UserReactivated` events                       | Constraint refuses while such an event exists   |
| 0024                                    | `DisplayNameChanged` events                    | Constraint refuses while such an event exists   |
| 0025                                    | Cancelled runs and `RunCancelled` events       | Refuses while either exists (ADR-0087)          |
| 0026                                    | Archived runs and `RunArchived` events         | Refuses while either exists (ADR-0087)          |
| 0029                                    | Voting closures (`close_reason = quorum`)      | Refuses while any closure exists                |
| 0030                                    | Notification history                           | Refuses while any notification exists           |
| 0030                                    | Webhook bindings and their sealed secrets      | Refuses while any binding exists                |
| 0031                                    | Activation deadlines                           | Refuses while any deadline is set               |
| 0032                                    | Run names and rename events                    | Refuses while any run is named or renamed       |
| 0034                                    | Permission for versions to share a bundle hash | Constraint refuses while two versions share one |
| 0037                                    | Webhooks and their secrets                     | Refuses while any webhook exists                |
| 0036                                    | Webhook step filters                           | Constraint refuses while a declaration has one  |
| 0045                                    | Completion times of archived runs              | Constraint refuses while such a run exists      |
| 0046                                    | Names of archived processes                    | Refuses while a process is archived             |
| 0013, 0015–0018, 0027, 0028, 0037, 0046 | Event and activation rule narrowing            | Constraint refuses while such rows exist        |

Migrations 0023 and 0024 keep only the constraint check. Their tests pin the
`IntegrityError` for the constraint name, so an explicit check would change that
error.

### Judgements on transient tables

Each of these tables refuses while it holds rows. The rows are not caches: each
one still decides what the engine does next.

- `login_failures` (0005): a counter that locks an account. Dropping it would
  let a locked-out client try again before the window ends.
- `revocation_receipt` (0006): the stored answer to a revocation request.
  Without it, a retried request is processed again.
- `login_attempt` (0008): an authorisation request that the user can still
  complete from their browser.
- `device_grant` (0009): an open provider device login, with its polling limits.
  The user can still finish it.
- `deployment_receipt` (0013): the version returned for a deployment key.
  Without it, a retried deployment creates a second version.
- `command_receipt` (0015): the original run view for a retry key. Without it, a
  retried start creates a second run.

Every row in these tables expires, so a refusal lasts only until the rows
expire. A developer who wants to go back past the revision either waits for the
expiry or deletes the rows.

### Downgrades that may run

These drop nothing the engine cannot rebuild, or change no data:

- Migration 0001 drops nothing. Migration 0011 only revokes a grant.
- Migration 0010 drops an index.
- Migration 0020 renames a table and column, and swaps `actor_source` values
  one-to-one (`participant` to `slot`).
- Migration 0028 drops `run_participant`, which events rebuild (ADR-0013). Its
  activation rule still refuses field-chosen activations, as a constraint.
- Migration 0030 drops `definition_declared_webhook`, which the stored bundle
  rebuilds, and the PgQueuer job queue, which only holds hints. Notifications
  and bindings are guarded above.
- Migration 0035 renames `run_appointee` back to `run_participant`.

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

- 2026-12-27: Migrations 0045 and 0046 listed.
- 2026-12-25: Migration 0035 listed. It only renames.
- 2026-12-24: Migration 0034 listed. Restoring its constraint is the guard.
- 2026-12-22: Accepted. Guards added to migrations 0002, 0003, 0004, 0007, 0012,
  0030 and 0031.
- 2026-12-22: Guards added to migrations 0005, 0006, 0008, 0009, 0013 and 0015,
  for login counters, login requests, device logins and retry receipts. Tests
  added for every existing guard. The may-run list now holds only caches,
  renames, value swaps and indexes.
- 2026-12-22: Guards take an ACCESS EXCLUSIVE lock on the tables they check,
  before the check, so a row inserted concurrently cannot escape the guard.
