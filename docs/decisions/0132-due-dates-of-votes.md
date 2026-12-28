# ADR-0132: A due date can close a vote

- **Status:** Accepted. Amends ADR-0103, ADR-0129 and ADR-0131.
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-28

## Context

ADR-0131 lets overdue work go to other people or end. It leaves votes open. A
vote must not wait for people who do not answer: not voting is an answer too.

## Decision

- The designer chooses for each vote whether its due date only informs or closes
  it (`cancelActivity="true"`). Deployed processes do not change.
- A vote that closes like that ends with the answers there are, and the reason
  `deadline`. Any block means blocked. With enough approvals it is approved.
  Otherwise the outcome is `expired`.
- Silence counts like an abstention: it does not lower the number of approvals
  that the vote needs (ADR-0129). The record shows that the person did not
  answer, not that they abstained.
- A vote already has a path for each outcome (ADR-0127, ADR-0129). So nothing
  leads from its timer, unlike for work. A path for `veto` or `expired` is
  required.
- This also closes a vote that waits for a named person (`pw:close`). They can
  still close it earlier.
- Nobody else can take over a vote, because its people were chosen to decide.
- The other rules of ADR-0131 hold: late votes are refused, the due date closes
  a vote once in a run, and a vote that opens too late does not close by itself.

## Consequences

A vote that leads back to itself starts again once. After that it is overdue and
waits for people, or for whoever closes it.

A small number of people can still not decide for everyone, because the target
stays. A process that wants a decision of those who voted needs a rule for that,
which does not exist.

## History

- 2026-12-28: Accepted.
