# Team sign-off: the process bundle

This folder holds the process itself: `bundle/process.bpmn` and its templates.
It is what a designer owns and deploys.

The scenario and its expected behaviour are in
`tests/golden/test_team_signoff.py`, next to the test that checks them.

Finance is an example group. Mary and Ben share responsibility for one sign-off.
Either can do it. All five steps use `pw:completion` with `one`. The parallel
join still waits for both Joe’s task and Alice’s task. Nobody votes.

With the separate reader configured, run `prozesswerk runs deliverables RUN_ID`
as each participant. The signers, Joe and Alice can read Jane’s summary while
their tasks wait. Joe and Alice can each submit `result` and `private`. Emily
can read both results but neither private note. When Emily submits
`deliverable`, Jane can read it. Each person keeps access to their own
submission.

Notes on the process:

- Ben is in Finance with Mary. Mary's sign-off completes the step, and Ben's
  task is cancelled as part of settling it (data model, tasks).
- Joe and Alice are separate tasks, each with one actor, joined by a parallel
  gateway. They are not one task with two actors.
