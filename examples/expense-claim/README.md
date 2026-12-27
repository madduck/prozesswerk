# Expense claim: what happens when nobody acts

This folder holds the process: `bundle/process.bpmn`. It shows a step that
escalates (ADR-0131).

1. **Claim.** Anyone in the group `Staff` starts a run and describes an expense.
2. **Pay.** Anyone in `Finance` pays it within five days.
3. **Handing over.** If nobody did, `Management` gets the step for two days. The
   people in `Management` do not see the run before that.
4. **Paid.** If someone paid, the run ends as `Paid`.
5. **Ask again.** If `Management` did not act either, the step ends. The starter
   gets a task to ask again, and the run ends as `Not paid in time`.

To create the groups, deploy the bundle and start a run, follow the steps of the
[finance approval example](../finance-approval/README.md#create-the-group-and-run-the-sample)
with the groups `Staff`, `Finance` and `Management` and this folder.

To see the step escalate sooner, change `P5D` to `PT2M` and `P2D` to `PT1M` in
the bundle. That is two minutes and one minute.
