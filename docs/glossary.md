# Glossary

Terms used across the specs. Where a term is code, the code is shown in
backticks. Other specs refer to these meanings. If a term needs a new meaning,
change it here first.

Entries marked (planned) are not implemented yet.

**Action label.** The words a process shows for a user task's main action, such
as "Sign off" or "Submit". Declared by the process (`pw:label`). See Process
vocabulary.

**Activation.** One occurrence of a step within a run. A user task's activation
holds its actors’ tasks, completion rule and outcome. A revert opens a new
activation. Table: `activation`.

**Actor.** A person who can act on a user task. An actor is always a declared
participant's member, the previous step's actor, or the starter (ADR-0052).

**Appointee.** A person picked in a form for one run. They see the run and get
its notices (ADR-0092, ADR-0109). Table: `run_appointee`.

**Attempt (planned).** One call to a service step's tool, with a recorded start
and outcome. A start with no outcome is an unknown outcome (ADR-0042).

**Bundle.** A definition as uploaded: a zip containing `process.bpmn`,
`templates/` and `assets/` (ADR-0048). A plain `process.bpmn` upload is a bundle
of that one file (ADR-0088).

**Candidate.** A person that a form offers as a choice: an active member of the
form field's participant (ADR-0109).

**Choice (planned).** One of the options an actor can pick on a user task, such
as "Sign off" or "Raise a concern". Each choice has an engine behaviour:
`count`, `note` or `veto`. Declared with `pw:choice`.

**Closing.** Ending an activation. On a voting step, this ends the voting phase.
A round closes by quorum (for auto-advancing steps) when everyone has answered,
or when a named person closes it (`pw:close`). Work also closes when its time
runs out. Planned: by the deadline of a vote, or by a forced override. A veto
does not close a round. Recorded as `ActivationClosed`.

**Completion rule.** How much work the step requires: one person, anyone in a
group, everyone or a specified number of people. Separate parallel steps have
separate rules.

**Count.** The submission code `count` records work done today. In a voting
round (planned), it contributes to quorum.

**Deliverable.** Work a step produces for a later step or as the result of the
run.

**Declared webhook.** A named webhook a definition declares, with the events it
receives. Each deployment has its own webhook of that name (ADR-0049, ADR-0112).

**Definition.** An immutable, versioned process: a bundle, hashed as a whole. A
run pins the definition it started with (ADR-0014).

**Deployment privilege.** The right to deploy definitions. Held by members of
`Designers` and `Administrators` (ADR-0035).

**Designer.** A member of `Designers`. Writes and deploys definitions.

**Engine vocabulary.** The fixed codes the engine implements: choice behaviours,
outcomes, event type names, state values. Language-neutral in meaning, English
in spelling, and never shown to people as text (ADR-0051).

**Escalation strategy.** What happens when a due date passes: other people get
the step, or it ends. A step can have several, one after another (ADR-0131).

**Handover.** An escalation that gives a step to other people, with a new due
date.

**Event.** An immutable record of something that happened. Each run has an
ordered log of events, and the log is the source of truth (ADR-0013).

**Expired.** The outcome of a vote that ends with too few approvals and no veto,
and of work whose time ran out. Code `expired`.

**Forced (planned).** The owner advances a step below its threshold, where the
definition allows it. Outcome `forced` (ADR-0041).

**Group.** A named set of people, managed in the identity provider or locally
(ADR-0003). `Administrators` and `Designers` are the two reserved groups.

**Head sequence (`head_seq`).** The sequence number of a run's last event. Used
to order writes.

**Idempotency key.** A client-supplied key that lets a retried request return
its first result rather than repeat its effect (ADR-0045).

**Interface.** Any client that presents the engine to people: a web application,
a command-line tool, or another system. Interfaces are out of scope for these
specs.

**Kickoff.** See Kickoff data.

**Kickoff data.** Input supplied when a run starts, validated by the start form,
which can include the first actor (ADR-0036).

**Outcome.** How a user task or service step settled, for routing. Written
today: `ok`, `veto` and `expired`. Planned: `forced` for user tasks and
`exhausted` for services. Routing uses outcomes, never the close reason
(ADR-0029).

**Owner.** The starter of a run. The owner may act as process owner: proxy
votes, forced closes and reverts of the immediately preceding step (ADR-0038,
ADR-0041).

**Park (planned).** A run waiting, not failed, because something must clear
first. Its status is `parked` and it records a reason. Parked runs are retried
indefinitely (ADR-0021).

**Park reason (planned).** Why a run is parked: `ServiceExhausted`,
`ActorResolutionFailed`, `InvalidCompletion`, `InvalidQuorum`,
`NoRouteAvailable` or `OutcomeUnknown`.

**Pinned.** Tied to one definition version. A run's transitions use the
definition it started with (ADR-0014).

**Process.** A set of steps and rules that coordinate work. A step can depend on
a deliverable or on several other steps. A vote is one possible activity, not a
requirement.

**Projection.** The read model derived from a run's events. The events are the
source of truth (ADR-0013).

**Proxy.** See Proxy vote.

**Proxy vote (planned).** A choice cast by the process owner for an actor who is
unavailable, with a required reason. Recorded with both names (ADR-0041).

**Quorum (planned).** The number of `count` votes that completes an
auto-advancing round. Written as a CEL expression: `one`, `majority`, `all`,
`count(n)`, `percent(p)`, `min(a, b)` (ADR-0016, ADR-0040).

**Reassignment (planned).** Changing the actors on an open task. Only declared
participants may be added (ADR-0052).

**Receipt.** The stored result of a request made under an idempotency key. Kept
until the key expires (ADR-0045).

**Reconciliation (planned).** A user task that settles an unknown outcome
(ADR-0042).

**Redaction.** Deleting a data record while leaving its event in place. The
event then shows as redacted (ADR-0024).

**Reopen.** Reverting a completed run to an earlier step, using the revert rules
(ADR-0038).

**Reversible (planned).** A property of a service step, `pw:reversible`. A
revert may not pass an irreversible step (ADR-0039).

**Revert.** Moving a run back to an earlier user task. The target and all that
follow from it are set aside, and the target opens a new activation (ADR-0038).

**Round (planned).** The voting phase of a voting step. Other steps have no
round. The activation holds the round’s state (ADR-0044).

**Run.** One execution of a definition, started by a starter. Runs are the thing
people follow and the thing audit reads (ADR-0013).

**Run name.** An optional label that the starter gives a run, at the start or
later. It is not form data, and each change is an event (ADR-0102).

**Run status.** `running` or `completed`. `parked` is planned. A projection of
the run's events.

**Service step.** A step the engine performs by calling a named tool, with
retries and an optional fallback (ADR-0021).

**Participant.** A named entry in a definition’s `pw:participants`, bound at
deployment to one person or one group (ADR-0052, ADR-0080). Steps refer to
participants by name. Membership of a group is read at activation.

**Start rule.** Who may start a definition: a group, a named person, or any
authenticated user (ADR-0035).

**Starter.** The person who started a run. Also its owner (see Owner).

**Step.** An element of a definition: a user task, a service task, a gateway or
an event. An activation is an occurrence of a step.

**System log.** Append-only record of privileged actions that belong to no
single run, such as deployments and membership changes (ADR-0043).

**Submission.** An actor’s response to a task. It can include a deliverable,
form data or, on a voting step, a vote.

**Task.** One actor's piece of a user task's activation: one row per actor per
activation. It records that actor’s progress and submission (ADR-0017).

**Task id.** The public identifier of a task (ADR-0047).

**Veto.** A choice that blocks the step. It does not end the round. When the
round closes, any veto makes the outcome `veto` (ADR-0040). Also the engine
behaviour of such a choice, `veto`.

**Vote (planned).** A choice cast in a voting round. Doing work or signing off
on behalf of a group does not by itself constitute a vote (ADR-0062).

**Webhook.** An endpoint of the deployment, with its URL and secrets.
Definitions refer to it by name and can share it (ADR-0112).
