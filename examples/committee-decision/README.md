# Committee decision: abstaining and closing a vote

This folder holds the process: `bundle/process.bpmn`. It shows a vote that a
chair closes (ADR-0129).

1. **Propose.** Anyone in the group `Committee` starts a run and writes a
   motion.
2. **Decide.** Every member of `Committee` votes in favour or abstains. The
   motion needs more than half of all members. An abstention does not lower that
   number.
3. **Closing.** The vote stays open until someone in the group `Chairs` closes
   it, even if there is a majority already. The chairs see how it stands. After
   seven days it closes by itself (ADR-0132). Whoever has not voted by then
   counts as having abstained.
4. **Adopted.** With a majority, the starter announces the decision. The run
   ends as `Adopted`.
5. **Not adopted.** Without a majority, the run ends as `Not adopted`.

To create the groups, deploy the bundle and start a run, follow the steps of the
[finance approval example](../finance-approval/README.md#create-the-group-and-run-the-sample)
with the groups `Committee` and `Chairs` and this folder.

To abstain, with or without a reason:

```sh
pwk tasks submit TASK_ID --head-seq N --choice note --reason "I was not there"
```

To close the vote as a chair, find it and use its `head_seq`:

```sh
pwk activations list
pwk activations close ACTIVATION_ID --head-seq N
```
