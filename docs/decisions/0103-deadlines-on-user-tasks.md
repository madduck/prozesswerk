# ADR-0103: Deadlines on user tasks

- **Status:** Accepted. Amended by ADR-0125, ADR-0131 and ADR-0132.
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`, once
  accepted
- **Date:** 2026-12-23

## Context

An open task or voting round with no response stays open for ever. Only an
administrator's cancel ends the run. ADR-0022 and ADR-0028 already say that
deadlines are boundary timers with calendar instants, and ADR-0040 says that a
round closes as `expired` when its deadline passes without quorum. The column
`activation.deadline_at` exists (migration 0031), but nothing writes it, and the
task lists already sort by it (ADR-0098).

The designer's rule is that a vote which has reached quorum must not expire. The
process continues. The engine counts the votes at the deadline and does not
depend on anyone closing the round by hand.

## Decision

ADR-0131 builds this for work, and ADR-0132 for votes. Both use a regular look
at the due dates instead of a job for each step.

1. A boundary timer on a user task sets the deadline. Its duration is ISO 8601,
   measured from the activation. A duration of one day or more needs a zone,
   given as `pw:timeZone`, so the deadline is a calendar instant (ADR-0028). An
   unknown zone is a deploy error.
2. When the activation opens, the engine stores the instant in `deadline_at` and
   queues one durable job for it, in the same transaction, as webhook deliveries
   do (ADR-0093).
3. When the job runs, it locks the activation. If the activation is already
   closed, the job does nothing. Otherwise it closes the step with the reason
   `deadline`, and the outcome follows from the count:
   - A voting step with quorum closes as `ok`, which is the normal outcome. This
     includes a round that reached quorum and waits for confirmation
     (`pw:close`, ADR-0040). The deadline never expires such a round.
   - A voting step below quorum closes as `expired` (ADR-0040).
   - A work step closes as `expired`. The run then follows the sequence flow
     that the timer labels `expired`, and outstanding tasks are cancelled.
4. The engine records `ActivationClosed` with reason `deadline`, followed by
   `StepCompleted` with the outcome. Replay checks these the way it checks
   cancellation.
5. The job runs in the API process with the webhook consumer, as it does today
   (ADR-0093). If that process is down, the job runs late. It is not lost. The
   job uses the stored instant, so replay never reads the clock.

## Consequences

- A designer must route every `expired` outcome. The deploy check rejects a
  timer with no outgoing flow, as it does for any other unrouted outcome
  (`docs/processes.md`).
- Expiry cannot be undone in this version. Reverts (planned) would need their
  own rule for an expired step.
- Not in this version: reminders, reassignment, escalation strategies
  (ADR-0022's catalogue, in a later ADR), business hours (ADR-0028), and a
  worker of its own.
- Werkbank can show `deadline_at` as soon as the engine writes it. The task
  lists already sort on it.

## Resolved questions

1. The first version routes the `expired` flow only. Escalation strategies come
   later, in their own change.
2. The confirmation rule is part of this decision (see step 3), so it is fixed
   before the confirmation feature exists.

## History

- 2026-12-23: Proposed.
- 2026-12-25: Amended by ADR-0125: a due date may inform without expiry.
- 2026-12-23: Accepted, with the first version limited to the `expired` flow.
- 2026-12-27: Amended by ADR-0131: other people can get the step first, and
  there is no job for each step.
- 2026-12-28: ADR-0132 builds it for votes.
