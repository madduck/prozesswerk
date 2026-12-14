# ADR-0037: Submissions per round

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

An actor may be asked to provide data, not only to check it. A later submission in the same round must be rejected, so the record is clear. Reverting a step reopens it, and the actor must then be able to change what they submitted before, without losing the history.

## Decision

Each actor submits at most once per round. A later submission from the same actor in that round is rejected with an error. Each round is opened by an activation: the first activation of a step, or a revert (ADR-0038). Within a round the current view holds each actor's submission. When a new round opens after a revert, its forms are prefilled from each actor's latest submission in the previous round, and a submission in the new round replaces that data in the current view. Every submission stays in the event log.

## Consequences

Concurrency and duplicate checks are per round. The current view of a step is a projection of the latest round's submissions. Prefill needs the previous round's data, so redacted data prefills as empty and the page says so (ADR-0024).

## History

- 2026-12-13: Accepted.
- 2026-12-13: A submission now carries a vote (ADR-0040) and may be a proxy vote (ADR-0041). The one-submission-per-round rule is unchanged.
- 2026-12-13: Rounds are folded into activations (ADR-0044). The rules here apply to the activation.
