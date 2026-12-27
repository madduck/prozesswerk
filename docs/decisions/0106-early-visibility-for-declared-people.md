# ADR-0106: Declared people see a run before their step opens

- **Status:** Accepted. Amends ADR-0072 and ADR-0075.
- **Specs:** `docs/processes.md`, `docs/user-stories.md`, `docs/api.md`,
  `docs/auth.md`, `docs/threat-model.md`, `README.md`
- **Date:** 2026-12-24

## Context

A run is visible to its starter, its past or present actors and its named people
(ADR-0072, ADR-0075, ADR-0092). A person declared for a step has no task until
that step opens. Until then the run is hidden from them, so a team member cannot
see the run they will act on, and it is missing from their list and from the
team queue. Everyone else on the run already sees it.

## Decision

- A user sees a running run while a step is still ahead for them. A step is
  ahead for a user when the definition declares the user as a person, or
  declares a group the user belongs to, and no activation of that participant
  has opened in the run.
- Group membership is read when the check runs. Once a step opens, its members
  are frozen and the task rule takes over (ADR-0092).
- The rule applies only to runs with status `running`. Completed, cancelled and
  archived runs drop out.
- The same rule feeds the run list, `GET /runs/{id}`, the team queue filter
  (ADR-0075) and change notices (ADR-0072). It stays one rule.
- A user who sees a run this way gets what other participants get: the run, its
  open steps and who each step waits on (ADR-0071). They get no history, forms
  or deliverables.
- Auditors and administrators are unchanged (ADR-0091).
- The rule uses the existing `definition_participant` and `activation` tables.
  No new table or migration is needed.

## Consequences

Team members see a run earlier, which lets them prepare. The cost is that a
member sees a run in which they may never act, for example when a gateway routes
past the declared step. Such a run stays visible until it completes or is
cancelled.

The rule is per participant, not per step. A participant bound to more than one
step counts as ahead only until its first step opens. Recording bindings per
step would need a table and a migration. That is deferred, with its trigger, in
`docs/notes-to-future-self.md`.

Rejected: showing a run only when a team step is open. It does not help the case
that prompted this decision, because the team's step is not open yet.

## History

- 2026-12-24: Accepted. Amends ADR-0072 (notices) and ADR-0075 (team queue).
- 2026-12-27: Amended by ADR-0131. Whoever gets a step only by a handover sees
  the run from then on.
