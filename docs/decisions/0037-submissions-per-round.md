# ADR-0037: Submissions per activation

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

An actor may be asked to provide data, not only to check it. A later submission
in the same activation must be rejected, so the record is clear. Reverting a
step reopens it, and the actor must then be able to change what they submitted
before, without losing the history.

## Decision

Each actor submits at most once per activation. Reject a second submission from
the same actor. A revert opens a new activation (ADR-0038). Prefill each actor’s
form from their latest submission in the previous activation. A new submission
replaces the previous one in the current view. Every submission stays in the
event log.

## Consequences

Check concurrent and duplicate submissions per activation. If the previous data
were redacted, leave the fields empty and tell the actor why (ADR-0024).

## History

- 2026-12-16: Apply the same rule to ordinary work and votes (ADR-0062).

- 2026-12-13: Accepted.
- 2026-12-13: A submission now carries a vote (ADR-0040) and may be a proxy vote
  (ADR-0041). The one-submission-per-round rule is unchanged.
- 2026-12-13: Rounds are folded into activations (ADR-0044). The rules here
  apply to the activation.
