# ADR-0087: Cancelling and archiving runs

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-21

## Context

An administrator has no way to stop a run that should not continue, for example
one that was started by mistake or superseded by a new version. Its waiting
people still see their tasks, and nothing records why the work stopped. Revert
(ADR-0038) moves a run back but does not stop it.

Archiving is the second step. A run that has ended is rarely needed, and it
should leave the default list. The user asked for archived runs to be deleted.
The event log is append-only (ADR-0013), so this decision keeps the events and
does not delete runs.

## Decision

- **Cancel.** `POST /api/v1/runs/{id}/cancel` takes `reason`: 1 to 1024
  characters, not blank, with no NUL character. It needs
  `X-Prozesswerk-Request: 1` and an `Idempotency-Key`. Only administrators may
  call it, and a caller who is not one gets 403 before the run is looked up. An
  unknown run returns 404. The response is the run, with status `cancelled`.
- In one transaction, the run is locked, its status becomes `cancelled`, and
  `RunCancelled` is recorded with the administrator and the reason. Every
  waiting task of the run becomes `cancelled`, with `closed_seq` set to that
  event. This applies the settling rule of `docs/data-model.md`.
- A run that is not running cannot be cancelled: 409 `run_not_running`.
- Submissions to a run that is not running return 409 `run_not_running`. This
  check comes before the task checks, so the reason is always the run state.
- Activations stay open in the log. `ActivationClosed` has no reason for a
  cancelled step, so none is recorded. No cancelled run shows an active step.
- Replay applies the cancellation to the run and task projections. It reports a
  mismatch if they differ.
- **Archive.** `POST /api/v1/runs/{id}/archive` takes the same headers and key,
  and no body. Only administrators may call it. It returns the run, with status
  `archived`, and records `RunArchived` with the administrator.
- Archiving needs a run that has ended: completed or cancelled. A running run
  returns 409 `run_not_cancelled`, because it must be cancelled first. An
  archived run returns 409 `run_already_archived`.
- An archived completed run keeps `completed_at`, its results and its
  deliverables. Migration `0045` lets an archived run have a completion time. It
  cannot go back to an earlier step (ADR-0124).
- `GET /api/v1/runs` leaves out archived runs. `?archived=true` lists only
  archived runs, and the usual visibility rules still apply.
- `GET /api/v1/runs?status=` keeps only runs that are `running`, `completed` or
  `cancelled`, and can be repeated. Filtering in the client leaves short or
  empty pages. `archived` stays a separate switch, so `status=archived`
  returns 422.
- **No delete.** Archiving is the end state. Archived runs keep their events and
  form values. Deleting them conflicts with ADR-0013. Erasing personal data is a
  separate question, deferred by ADR-0024.
- Both commands use command receipts, as checklist starts and submissions do. A
  retry with the same key returns the first response for the same request, and
  the administrator check runs first, so a retry cannot bypass it.
- Migrations `0025` and `0026` widen the run status and event type constraints.
  Each downgrade is refused while the rows it would remove exist.

## Consequences

Cancellation is final in this version. There is no un-cancel. A cancelled run
cannot be reopened, and reopening a completed run (ADR-0038) does not apply to
cancelled ones.

People are not notified of a cancellation yet. Notifications for run events are
still planned. Cancellation reasons are personal data in the log, like proxy
reasons (ADR-0083).

Any future job that advances a run must check the run status first. Jobs already
re-check state (`docs/data-model.md`), so this follows the same rule.

Keep the administrator group small. An administrator can now stop any run.

## History

- 2026-12-27: Completed runs can be archived too. Archiving is the end state, so
  the question of deleting runs is closed.
- 2026-12-25: `status` filter on the run list.
- 2026-12-21: Accepted.
