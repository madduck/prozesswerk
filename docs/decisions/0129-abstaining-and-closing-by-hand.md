# ADR-0129: Abstaining, and closing a vote by hand

- **Status:** Accepted. Amends ADR-0040, ADR-0071 and ADR-0127. Amended by
  ADR-0132.
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`
- **Date:** 2026-12-27

## Context

ADR-0040 decided that people can abstain (`note`) and that a named person can
close a round (`pw:close`). It left open which steps allow an abstention. An
abstention also adds a third result: everyone has answered and nobody blocked,
but there are too few approvals. ADR-0127 requires a path for each outcome.

## Decision

### Abstaining

- `pw:note` on a voting step lets its actors abstain. Without it, they cannot,
  because older processes have no path for a vote that falls short.
- A reason is optional. An abstention answers no form.
- It does not lower the number of approvals that the step needs. More than half
  of five stays three.

### A vote that falls short

- The outcome is `expired`, as ADR-0040 says for a round without quorum. It is
  possible with `pw:note` or `pw:close`.
- It takes the path of a block unless the designer draws a flow with
  `pw:outcome="expired"`. Most processes treat both as "not approved". That
  path, `veto`, also serves a vote that nobody can block, so that a change of
  these options needs no new drawing.
- A path that leads back may also lead to the vote itself. The same question is
  then asked again.

### Closing by hand

- `pw:close` names who closes the vote: the starter or a participant. Any one of
  its members can close it.
- They are fixed when the vote opens, as the actors are (ADR-0017), and recorded
  in `StepActivated`. If there is nobody, the step does not open.
- The vote stays open until then, even if everyone has approved. Closing it
  early gives the result of the answers so far.
- The caller sends the revision that they saw. If someone has voted since,
  closing is refused.
- Administrators get no right of their own.

### Who sees what

Whoever may close a vote sees how each person voted, and how the vote stands.
They also see the run. If a vote starts again itself, its voters learn that it
fell short, but not how the others voted. `GET /activations` lists the votes
that wait for them, because they have no task.

## Consequences

An account cannot be deactivated while an open vote waits for that person alone.
If the vote must go on without them, someone sends the run back to an earlier
step. The vote then opens again and names the closers of that day.

`TaskView.blocks` is replaced by `unapproved`, which also covers a vote that
fell short.

## History

- 2026-12-27: Accepted.
- 2026-12-28: Amended by ADR-0132: a due date can also close a vote.
