# Team sign-off: the process bundle

This folder holds the process itself: `bundle/process.bpmn` and its templates. It is
what a designer owns and deploys.

The scenario and its expected behaviour are in `tests/golden/test_team_signoff.py`, next
to the test that checks them.

Notes on the process:

- Ben is in Finance with Mary. Mary's sign-off completes the step, and Ben's task is
  cancelled as part of settling it (data model, tasks).
- Joe and Alice are separate tasks, each with one actor, joined by a parallel gateway.
  They are not one task with two actors.
