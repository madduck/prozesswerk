# ADR-0075: Team queue within run visibility

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-20

## Context

Werkbank wants to show the runs waiting on a team. A team queue could show runs
to everyone in the team, but that would reveal runs that members take no part
in. ADR-0071 and the run visibility rule already decide who sees a run.

## Decision

- `GET /runs?team=<group name>` keeps only the runs the caller can already see:
  starters, past or present actors, auditors and administrators (US-DIS-01).
- A run waits on a team when an open step is bound to that group at deployment.
  Current membership does not count.
- The filter adds no access. Unknown group names give an empty page, not an
  error.
- A team queue is therefore a filter on the run list, not a separate list. The
  team membership check is not needed, because visibility already limits the
  result.

## Consequences

A team member who takes no part in a run does not see it in the team queue. An
auditor or administrator sees every run waiting on the team. Showing team-wide
work to members needs a new rule, which would be a new decision.

## History

- 2026-12-20: Accepted.
- 2026-12-24: Amended by ADR-0106: a user declared for a step that is still
  ahead sees the run. The queue's own test is unchanged: an open step bound to
  the team. A member can therefore see a run in the queue through another step
  that is still ahead, and this rule does not show a run for a team's pending
  step alone.
