# Proposal review: a vote that can be blocked

This folder holds the process: `bundle/process.bpmn`. It shows a step that can
end in two ways (ADR-0127).

1. **Draft.** Anyone in the group `Panel` starts a run and writes a proposal.
2. **Review.** Every member of `Panel` approves or blocks it. The vote ends when
   everyone has answered. One block is enough to block the proposal.
3. **Blocked.** The run goes back to Draft. The starter reads who blocked it and
   why, and starts from the earlier text. Then everyone votes again.
4. **Approved.** The starter publishes the proposal. The run ends as
   `Published`.

To create the group, deploy the bundle and start a run, follow the steps of the
[finance approval example](../finance-approval/README.md#create-the-group-and-run-the-sample)
with the group `Panel` and this folder.

To block, give a reason:

```sh
pwk tasks submit TASK_ID --head-seq N --choice veto --reason "The total is wrong"
```
