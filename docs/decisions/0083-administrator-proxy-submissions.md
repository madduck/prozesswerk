# ADR-0083: Administrator proxy submissions

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`,
  `docs/threat-model.md`
- **Date:** 2026-12-21

## Context

A person can be unavailable while a step waits on them: away, ill, or without
access. Administrators need a way to move such a step along. Signing in as that
person, or issuing them a token, would give the administrator everything that
person can do, and the audit trail could not tell the two apart. Engine tokens
are issued only to the account holder (ADR-0001, ADR-0006), and that stays so.

ADR-0041 lets the process owner record a vote for an absent actor, gated by the
step's `pw:proxy`. That decision is accepted but not yet implemented. It covers
the owner, not administrators. This decision extends the same gate and the same
record to administrators.

## Decision

An active administrator can record a submission for a waiting task that is
assigned to another person, using the existing route
`POST /api/v1/tasks/{id}/submissions`.

- The submission carries a `reason` (one line, at most 1024 characters). The
  reason is what makes it a proxy. Without it, the caller must be the assigned
  actor, as before.
- A proxy needs all of the following, checked in this order:
  1. The caller is an active administrator. Otherwise 403.
  2. The task is not assigned to the caller. Otherwise 409 `use_own_submission`.
     A person completes their own work without a reason.
  3. The step declares `pw:proxy` on its user task. Otherwise 403.
- The same stale-revision, closed-activation and form rules apply as for a
  normal submission.
- The `TaskSubmitted` event has `submitted_by` set to the administrator,
  `on_behalf_of` set to the assigned person, `source` set to `proxy` and the
  reason. The task row records the administrator as `submitted_by_id`, the
  reason, and `source = 'proxy'`.
- No token, session or credential of the assigned person is created or used.
- Task `source` gains the value `proxy`. The check constraint on submitted tasks
  and the new `reason` column are added in migration 0021 (ADR-0031).

The owner's `pw:proxy ownerAsActor` option does not apply to administrators.
Administrators are always refused on their own task.

## Consequences

Every proxy submission names both the administrator and the person it stands
for, and gives a reason. Audit shows who acted and for whom. Because the step
must opt in, a designer decides which steps can be completed this way.

The administrator grant becomes more powerful on opted-in steps, because it can
now complete work that others were assigned. Keep the number of administrators
small. The person is not notified yet (see `docs/notes-to-future-self.md`).

## History

- 2026-12-21: Accepted. Uses the task route and the `pw:proxy` gate, as in
  ADR-0041, rather than a separate route.
