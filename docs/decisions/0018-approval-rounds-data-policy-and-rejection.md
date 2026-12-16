# ADR-0018: Approval rounds, data policy and rejection

- **Status:** Partly superseded by ADR-0040 and ADR-0041
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Several actors may submit data for one step. Silent merging of conflicting
values is the worst outcome, and failing a whole process over a typo is too
harsh.

## Decision

The remaining data policy, `collate`, keeps each actor’s submission keyed by
actor id. It applies even when nobody votes (ADR-0062).

**Historical rules, superseded by ADR-0040 and ADR-0041:** `compare` requires
named fields to agree. On disagreement the round is voided, every actor
resubmits, and the voided approvals stay in the log. The default rejection
policy fails the round. A rejection follows a `veto` flow if the definition has
one, otherwise the run completes with the rejection recorded.

## Consequences

Later steps can read each person’s input separately. A difference between two
submissions does not by itself reopen the step.

## History

- 2026-12-16: Clarify that collecting data does not require approval (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: Per-actor submission rule moved to ADR-0037. A later submission in
  the same round is rejected; a revert opens a new round.
- 2026-12-13: Superseded in part by ADR-0040 and ADR-0041. Compare mode removed.
  Rejection replaced by `veto`, and disagreement recorded separately.
