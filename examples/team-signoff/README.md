# Team sign-off: the process bundle

This folder holds the process itself: `bundle/process.bpmn` and its templates.
It is what a designer owns and deploys.

The scenario and its expected behaviour are in
`tests/golden/test_team_signoff.py`, next to the test that checks them.

Finance is an example group. Mary and Ben share responsibility for one sign-off.
Either can do it. All five steps use `pw:completion` with `one`. The parallel
join still waits for both Joe’s task and Alice’s task. Nobody votes.

Notes on the process:

- Ben is in Finance with Mary. Mary's sign-off completes the step, and Ben's
  task is cancelled as part of settling it (data model, tasks).
- Joe and Alice are separate tasks, each with one actor, joined by a parallel
  gateway. They are not one task with two actors.
