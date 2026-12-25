# Assign work: the process bundle

This folder holds the process: `bundle/process.bpmn`. The scenario and its
expected behaviour are in `tests/golden/test_assign_work.py`.

1. **Start.** Anyone in the group `Technical Board` can start a run. The start
   form asks for one person, `responsible`, from the same group (ADR-0110).
2. **Do the work.** The person picked gets the only task. The run completes when
   they submit it.

The first step takes its actor from the start form. Its `pw:actor` names the
start event as the `step`.
