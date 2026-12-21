# Glossary

Terms used across the specs. Where a term is code, the code is shown in
backticks. Other specs refer to these meanings. If a term needs a new meaning,
change it here first.

**Action label.** The words a process shows for a user task's main action, such
as "Sign off" or "Submit". Declared by the process (`pw:label`). See Process
vocabulary.

**Activation.** One occurrence of a step within a run. A user task's activation
holds its actors’ tasks, completion rule and outcome. A revert opens a new
activation. Table: `activation`.

**Actor.** A person who can act on a user task. An actor is always a declared
participant's member, the previous step's actor, or the starter (ADR-0052).

**Bundle.** A definition as uploaded: a zip containing `process.bpmn`,
`templates/` and `assets/` (ADR-0048). A plain `process.bpmn` upload is a bundle
of that one file (ADR-0087).

**Choice.** One of the options an actor can pick on a user task, such as "Sign
off" or "Raise a concern". Each choice has an engine behaviour: `count`, `note`
or `veto`. Declared with `pw:choice`.

**Closing.** Ending an activation. On a voting step, this ends the voting phase.
A round closes by quorum (for auto-advancing steps), by a named actor
(`pw:close`), by its deadline, or by a forced override. A veto does not close a
round. Recorded as `ActivationClosed`.

**Completion rule.** How much work the step requires: one person, anyone in a
group, everyone or a specified number of people. Separate parallel steps have
separate rules.

**Count.** The submission code `count` records work done. In a vote it
contributes to quorum.

**Deliverable.** Work a step produces for a later step or as the result of the
run.

**Declared webhook.** A named webhook a definition declares, with the events it
receives. It is bound to an endpoint per deployment (ADR-0049).

**Definition.** An immutable, versioned process: a bundle, hashed as a whole. A
run pins the definition it started with (ADR-0014).

**Deployment privilege.** The right to deploy definitions. Held by members of
`Designers` (ADR-0035).

**Designer.** A member of `Designers`. Writes and deploys definitions.

**Engine vocabulary.** The fixed codes the engine implements: choice behaviours,
outcomes, event type names, state values. Language-neutral in meaning, English
in spelling, and never shown to people as text (ADR-0051).

**Escalation strategy.** An action that fires once when a boundary timer does.
Strategies so far: assign a person, assign a group, notify, route. The catalogue
is pending (ADR-0022).

**Event.** An immutable record of something that happened. Each run has an
ordered log of events, and the log is the source of truth (ADR-0013).

**Expired.** The outcome when a user step reaches its deadline without enough
submissions and no veto takes precedence. Code `expired`.

**Forced.** The owner advances a step below its threshold, where the definition
allows it. Outcome `forced` (ADR-0041).

**Group.** A named set of people, managed in the identity provider or locally
(ADR-0003). `Administrators` and `Designers` are the two reserved groups.

**Idempotency key.** A client-supplied key that lets a retried request return
its first result rather than repeat its effect (ADR-0045).

**Interface.** Any client that presents the engine to people: a web application,
a command-line tool, or another system. Interfaces are out of scope for these
specs.

**Kickoff data.** Input supplied when a run starts, validated by the start form,
which can include the first actor (ADR-0036).

**Outcome.** How a user task or service step settled, for routing. User tasks:
`ok`, `veto`, `expired`, `forced`. Services: `ok`, `exhausted`. Boundary timers:
`expired`. Routing uses outcomes, never the close reason (ADR-0029).

**Owner.** The starter of a run. The owner may act as process owner: proxy
votes, forced closes and reverts of the immediately preceding step (ADR-0038,
ADR-0041).

**Park.** A run waiting, not failed, because something must clear first. Its
status is `parked` and it records a reason. Parked runs are retried indefinitely
(ADR-0021).

**Park reason.** Why a run is parked: `ServiceExhausted`,
`ActorResolutionFailed`, `InvalidCompletion`, `InvalidQuorum`,
`NoRouteAvailable` or `OutcomeUnknown`.

**Process.** A set of steps and rules that coordinate work. A step can depend on
a deliverable or on several other steps. A vote is one possible activity, not a
requirement.

**Proxy vote.** A choice cast by the process owner for an actor who is
unavailable, with a required reason. Recorded with both names (ADR-0041).

**Quorum.** The number of `count` votes that completes an auto-advancing round.
Written as a CEL expression: `one`, `majority`, `all`, `count(n)`, `percent(p)`,
`min(a, b)` (ADR-0016, ADR-0040).

**Reassignment.** Changing the actors on an open task. Only declared
participants may be added (ADR-0052).

**Redaction.** Deleting a data record while leaving its event in place. The
event then shows as redacted (ADR-0024).

**Reopen.** Reverting a completed run to an earlier step, using the revert rules
(ADR-0038).

**Reversible.** A property of a service step, `pw:reversible`. A revert may not
pass an irreversible step (ADR-0039).

**Revert.** Moving a run back to an earlier user task. The activations after the
target close as `reverted`, and the target opens a new activation (ADR-0038).

**Round.** The voting phase of a voting step. Other steps have no round. The
activation holds the round’s state (ADR-0044).

**Run.** One execution of a definition, started by a starter. Runs are the thing
people follow and the thing audit reads (ADR-0013).

**Run status.** `running`, `parked` or `completed`. A projection of the run's
events.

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

**Vote.** A choice cast in a voting round. Doing work or signing off on behalf
of a group does not by itself constitute a vote (ADR-0062).

**Webhook binding.** A deployment's endpoint for a declared webhook: URL, secret
and auth mode. Keyed by process name, so it applies to every version (ADR-0049).
