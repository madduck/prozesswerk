# Processes

Status: draft. Text marked **Planned** describes design that the code does not
have yet.

This document specifies how `prozesswerk` defines, runs, retries, and records
processes. `docs/auth.md` covers who may act. This document covers what they act
on, how the engine records it, and how it recovers when things fail.

## Purpose

Prozesswerk coordinates dependent work (ADR-0062). Think of a shared to-do list.
A writer delivers a draft. An editor checks it. An illustrator and a typesetter
can then work in parallel. Publication waits for both deliverables. Nobody has
to vote. A process can also organise a vote when a team needs a decision.

## Vocabulary

The engine has its own fixed vocabulary, and each process supplies the words
people read (ADR-0051).

- **Engine vocabulary:** submission codes `count`, `note` and `veto`; outcomes
  `ok`, `veto` and `expired` (today), and planned `forced`, and for services
  `ok` and `exhausted`; event type names. These are codes, part of the API
  contract, and never shown as text.
- **Process vocabulary:** action labels, titles, and planned choice labels and
  outcome labels and planned email text, all declared in the bundle.

For example, `<pw:label action="Submit draft" done="Draft submitted"/>` names an
action and its result. Submitting the draft counts as work done. It does not
mean the writer approved the draft.

## Principles

- The engine provides tools. A process is data: a BPMN definition with `pw:`
  extensions. No process needs bespoke code or a bespoke UI.
- Build on existing libraries wherever one fits. Write our own code only where
  the requirements are specific to us.
- Definitions are immutable. A run keeps the definition it started with.
- The event log is the source of truth. Current state is a fold over it, and
  replaying the same definition and events yields the same state.
- The engine runs unattended. No step waits for an administrator. Overdue work
  goes to other people or ends, as the definition says (ADR-0131). Planned:
  failures of service tasks are retried or routed.

## Concepts

- **Definition:** an immutable, versioned BPMN document with `pw:` extensions.
  Identified by an id, a version, and a content hash.
- **Run:** one execution of a definition. Pins the definition id, version and
  hash for its whole life.
- **Step:** a user task in the definition, activated during a run. Service tasks
  are planned.
- **Activation:** one occurrence of a step within a run. Retries of a service
  task belong to one activation.
- **Actor:** a user who may act on a user task. Every user task has exactly one
  actor source, resolved at activation.
- **Task:** one actor’s work in an activation. Each task has its own id, state
  (ADR-0047).
- **Submission:** an actor’s response, including any requested deliverable.
- **Completion rule:** what must be done before the step can finish.
- **Round:** the part of a voting step in which actors can cast votes.
- **Event:** an immutable record of something that happened.

## Definitions

A definition is a bundle: a folder, uploaded as a zip, with `process.bpmn`, a
`templates/` folder and an `assets/` folder (ADR-0048). The bundle is hashed as
a whole and immutable, like any definition. Place `process.bpmn` at the root of
the ZIP. Use stored or deflated files, with `/` between path components. Omit
empty folders if you want. Do not include links, encrypted entries or other
top-level files. `BundleConfig` limits both the upload and its expanded
contents. File paths and bytes determine the digest (ADR-0014). File order,
compression and timestamps do not affect it. A bundle that holds only
`process.bpmn` may instead be uploaded as that plain BPMN file, which the engine
wraps (ADR-0088).

- Deploying makes the content the latest version. If the latest version already
  has the same content, deploying returns it. Otherwise it creates a new
  version, so you can restore older content by deploying it again (ADR-0014).
- A run pins its definition for life. Runs already in progress are never moved
  to a new version.
- An administrator can archive a process that is no longer used. It leaves the
  list and cannot be started, and runs in progress continue. Deploying it again
  restores it (ADR-0128).

## Notifications in the definition

Planned: a user task declares its email with `pw:notify`. The template is a
plain text file in `templates/`, with named placeholders such as `{step_name}`.
The element names the placeholders the template may use: run id, step name,
deadline, and task id. Templates may not contain links to interfaces, which are
out of scope here.

Template rules:

- A placeholder may name only a variable the step declares. Form values are
  never declared, so an email cannot carry redacted data.
- Use UTF-8. Write `{run_id}`, `{step_name}`, `{deadline}` or `{task_id}`.
  Braces are reserved for these names. The checker rejects HTML tags and literal
  HTTP and HTTPS links.
- Values are inserted as plain text, once. A value that contains another
  placeholder stays unchanged. Line breaks in a subject become continuations of
  the same header. The body keeps its line breaks.
- There are no conditionals, loops or expressions, and no HTML.
- Every template is checked at deploy: placeholders declared, size within the
  configured limit.
- Limits are engine configuration (`BundleConfig`).

Formatted or HTML email is not supported by the engine. A process that needs it
declares a webhook and renders the message in the receiver (ADR-0049).

## Declared webhooks

A definition declares named webhooks, each with the run event types it receives.
The bundle names the webhook and its events, and nothing else:

```xml
<extensionElements>
  <pw:webhook name="finance" events="RunStarted TaskSubmitted"/>
</extensionElements>
```

- `name` matches `[a-z][a-z0-9-]{0,62}` and is unique within the process.
- `events` is a non-empty, space-separated list of run event types from the
  event table below. Each entry appears once.
- To receive an event for one step only, add the BPMN ID of the user task:
  `StepCompleted::draft`. Repeat the entry for more steps (ADR-0112). This works
  for `StepActivated`, `TaskCreated`, `TaskSubmitted`, `ActivationClosed` and
  `StepCompleted`. Without a step, the webhook receives the event for every
  step. One declaration cannot list an event both with and without a step.
- The engine applies the step filter before it queues a delivery. The filter
  does not change the payload.
- Deployment refuses an invalid declaration with a definition error:
  `invalid_webhook`, `unknown_webhook_step` or `duplicate_webhook`.

Rule: what is versioned with the process is what the process does. Where it goes
is deployment configuration. A designer or administrator creates a webhook with
that name in the deployment, with `webhooks create` or in Werkbank (ADR-0112).
Several definitions can name the same webhook. Changing its URL needs no new
version, and it applies to running runs too. Deployment succeeds without the
webhook, and its answer lists the missing names in `unbound_webhooks`. Until the
webhook exists, each matching event is recorded as an `unbound` notification and
nothing is sent. See Notifications.

## Process icon

A definition may name an icon for the interface (ADR-0121):

```xml
<extensionElements>
  <pw:icon name="clipboard-check"/>
</extensionElements>
```

- `name` is a Lucide icon name in kebab-case. It matches `[a-z][a-z0-9-]{0,62}`.
  The engine does not check that Lucide has the icon.
- A process declares at most one icon. Without one, the process has none.
- Deployment refuses a malformed name with `invalid_icon`.
- The definition view returns `icon`, the name or null. The interface shows a
  default icon for a name it does not know.
- Changing the icon creates a new version, because the icon is part of the BPMN.

## BPMN approach

Decided: we build on SpiffWorkflow for BPMN parsing, the process graph and token
semantics. It is pure Python and depends only on lxml.

The CEL and replay probes passed (ADR-0015). See ADR-0027 before considering a
replacement.

Three things are ours regardless of the library:

1. **Script engine.** SpiffWorkflow has a pluggable script engine. Its default
   executes Python. Planned: we replace it with CEL, so conditions and
   expressions are deterministic and cannot perform side effects. This is
   required.
2. **Event log.** Every transition is recorded as an event. SpiffWorkflow's
   serialised state may be kept as a snapshot for speed, but it is never the
   source of truth. A snapshot must be reproducible by replaying events. A test
   enforces this.
3. **Allowed subset.** Deployment validates a definition against the subset
   below and rejects anything else, naming the element and its location. This is
   a deployment rule, not a limit on the library.

`process.bpmn` contains one `process` inside `definitions`. Use the BPMN model
namespace. The file may also hold the diagram positions and the `incoming` and
`outgoing` references that a modeler writes. The engine stores them but does not
read them (ADR-0107). The XML reader rejects document type declarations,
including internal and external entity definitions. It reports one-based line
and column numbers for unsupported elements. The structural check is only the
first step: extensions, references, forms and expressions still need semantic
validation.

SpiffWorkflow supports roughly two dozen element types, plus loops, subprocesses
and events. The parser knows seven node types. Deployment accepts six of them
today (`startEvent`, `endEvent`, `userTask`, `boundaryEvent`, `parallelGateway`
and `exclusiveGateway`), plus `sequenceFlow`. The other rows are planned:

| Element            | Notes                                                                                                            |
| ------------------ | ---------------------------------------------------------------------------------------------------------------- |
| `startEvent`       | One per process. Starts a run. May carry `pw:startForm` (ADR-0079).                                              |
| `endEvent`         | Completes the run. Several are allowed. The run shows the names of those it reached.                             |
| `userTask`         | Requires `pw:actor`. A form is optional.                                                                         |
| `serviceTask`      | Planned. Calls a named engine tool. Requires `pw:call`.                                                          |
| `boundaryEvent`    | Timer only, attached to a user task. Sets a due date (ADR-0125) and what happens then (ADR-0131).                |
| `exclusiveGateway` | Chooses the path after a step that can be blocked, or brings paths together (ADR-0127). Planned: CEL conditions. |
| `parallelGateway`  | Fork and join. Joins wait for all incoming flows.                                                                |
| `sequenceFlow`     | Connects two nodes. `pw:outcome` names the outcome it is for. Planned: CEL.                                      |

Nodes and sequence flows need distinct, non-empty IDs. Each sequence flow
connects two nodes. Every node must be reachable from the single start event. A
timer attaches to a user task instead of receiving an incoming flow. End events
cannot have outgoing flows. Only end events and boundary timers may have no
outgoing flow. Planned: a default flow must leave the gateway that names it. A
merge with one outgoing flow needs no default.

Message and signal events, sub-processes, call activities, loops, script tasks
and business rule tasks are not in this version. Each is rejected at deploy
time.

## Example: team sign-off

The first example to build against. It uses only features the subset already
has.

1. **Jane** does a task (a single actor, a form).
2. **Any member of Finance** signs off. Finance is the example’s group name.
3. **Joe and Alice** each complete a different task, in parallel (two user
   tasks, each with its own person actor, joined by a parallel gateway).
4. **Emily** finalises and submits the deliverable (a single actor, a form, then
   the end event).

Joe cannot finish Alice’s work. Their separate branches join only when both
steps finish. If each had to complete the same checklist instead, one step could
require both submissions. Neither case is a vote.

## Extensions

All extensions live in the `pw:` namespace inside `extensionElements`. These
fragments show a panel voting on a proposal and a service publishing a document.
The panel, tool and retry policy belong to this example. Several elements shown
here are planned: `pw:call`, `pw:retry` and `pw:onExhausted`. Deployment rejects
them today.

```xml
<userTask id="review" name="Vote on proposal">
  <extensionElements>
    <pw:actor source="participant" ref="panel"/>
    <pw:quorum expr="majority"/>
    <pw:veto/>
    <pw:close source="participant" ref="chairs"/>
    <pw:form>{"type": "object",
      "required": ["approved"],
      "properties": {"approved": {"type": "boolean"}}}</pw:form>
  </extensionElements>
</userTask>

<serviceTask id="publish" name="Publish document">
  <extensionElements>
    <pw:call tool="documents.publish">
      <pw:input name="document" expr="draft.document"/>
    </pw:call>
    <pw:retry policy="publication"/>
    <pw:onExhausted target="notify_editor"/>
  </extensionElements>
</serviceTask>
```

| Element          | Applies to         | Required                          | Meaning                                                                                                                                                                                                                                           |
| ---------------- | ------------------ | --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pw:actor`       | User task          | Yes                               | Who may act. Only `source="participant"` works today. See Actor resolution.                                                                                                                                                                       |
| `pw:form`        | User task          | No                                | JSON Schema for each actor's submission.                                                                                                                                                                                                          |
| `pw:completion`  | Ordinary user task | No, default `one`                 | `one`, `majority`, `all`, `count(n)` or `percent(p)`. See Completing work.                                                                                                                                                                        |
| `pw:quorum`      | Voting task        | Yes                               | As for `pw:completion`.                                                                                                                                                                                                                           |
| `pw:veto`        | Voting task        | No, default not allowed           | Any actor may block the step. See Paths by outcome.                                                                                                                                                                                               |
| `pw:note`        | Voting task        | No, default not allowed           | Any actor may abstain (ADR-0129).                                                                                                                                                                                                                 |
| `pw:close`       | Voting task        | No                                | Who closes the vote: `source="starter"`, or `source="participant"` with `ref`. Without it, the vote closes by itself.                                                                                                                             |
| `pw:proxy`       | User task          | No, default not allowed           | Whether an administrator (ADR-0083) may complete a task for its actors. The owner (ADR-0041) is planned. Planned option `ownerAsActor` (default `forbid`) controls whether the owner may also do so for their own task; administrators never may. |
| `pw:advance`     | User task          | No, default `belowQuorum="false"` | Planned. Whether the process owner may close without quorum.                                                                                                                                                                                      |
| `pw:escalation`  | Boundary timer     | No                                | What happens when the due date passes: a list of `pw:assign` with `source`, `ref` and `within` (ADR-0131). See Escalation.                                                                                                                        |
| `pw:call`        | Service task       | Yes                               | Planned. Tool name and input expressions.                                                                                                                                                                                                         |
| `pw:retry`       | Service task       | No, default `standard`            | Planned. Named retry policy. See Retry policies.                                                                                                                                                                                                  |
| `pw:onExhausted` | Service task       | No, default `park`                | Planned. Where to go when retries run out.                                                                                                                                                                                                        |
| `pw:reversible`  | Service task       | No, default `true`                | Planned. Set `false` to refuse any revert that would pass this task (ADR-0039).                                                                                                                                                                   |

Sequence flow conditions are CEL. CEL is deterministic and not Turing-complete.

## Actors

A definition declares its participants by name, each a person, a group or a
people list (ADR-0052, ADR-0115). Steps refer to participants by name. The
declared participants are the complete set of people the process can involve.

```xml
<pw:participants>
  <pw:participant name="jane" person="jane"/>
  <pw:participant name="finance" group="Finance"/>
  <pw:participant name="joe" person="joe"/>
  <pw:participant name="alice" person="alice"/>
  <pw:participant name="emily" person="emily"/>
  <pw:participant name="party">
    <pw:member person="jane"/>
    <pw:member person="ben" provider="oidc:https://example.org"/>
  </pw:participant>
</pw:participants>
```

Participant names must be unique. Each participant names exactly one `person`,
one `group`, or one or more `pw:member` children. A bare `person` names a local
username. For an OIDC subject, specify the provider, for example
`<pw:participant name="writer" person="123" provider="oidc:https://example.org"/>`.
Deployment resolves the provider and subject to a user ID, or a group name to a
group ID. Unknown references fail deployment. Group participants cannot name a
provider. Only activation resolves the members.

A people list names its members, not a group. It has no `person` or `group`
attribute. Each `pw:member` names a `person`, and may name a `provider` (default
`local`), as a participant does. Each member must be unique: the same person and
provider may not appear twice. Deployment resolves each member to a user ID and
fails on an unknown one. A people list does not follow changes to any group, and
each active member acts as the person would. It is a fixed set, not a group with
exclusions (ADR-0115).

A user task has one `pw:actor`. Set `source="participant"` and `ref` to the
participant name, not the group name or username. For `source="starter"`, omit
`ref` (ADR-0092).

A step's actor is one of:

| Source             | Resolves to                                                                                                                                       |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| A participant name | The person, or the current members of the group.                                                                                                  |
| `previous`         | Planned. The actors who completed the previous step, within the declared set.                                                                     |
| `starter`          | The person who started the run, if still active.                                                                                                  |
| `field`            | The person or people that a required field of an earlier step or of the start form named (ADR-0092, ADR-0110). Set `step` and `field`, not `ref`. |

Rules:

- A step may name only a declared participant, or the starter. Anything else is
  rejected at deploy.
- Resolution fails the step, rather than defaulting, when a named person is
  inactive or a group is empty. Today this raises `ValueError`, and
  `POST /api/v1/runs` returns HTTP 422. Nothing parks the run. Parking is
  planned (see Parking).
- Group membership is read at activation and frozen for the step.
- The kickoff's first actor is chosen from declared participants, or fixed by
  the definition. A start form offers the choice through a `first_participant`
  enum, and only when the start event leads straight to a user task (ADR-0079).
- Visibility follows the people who have been actors on a run, and the people
  declared for a step still ahead (ADR-0106). Deactivated accounts do not count.
  A person in no declared participant never sees the run through the process.
  Once a step opens, its declared participant no longer makes the run visible;
  the step's tasks do.

## Completing work

Assignment determines who can act. Completion determines when to move on. For an
individual task, the assigned person finishes the work. For a shared task, any
one eligible person can finish it. A team can also require everyone or a
specified number of different people to submit. Once the rule is met, the engine
cancels any remaining tasks for that step, not other branches.

Use `<pw:completion expr="one"/>` for ordinary work and `pw:quorum` instead for
voting. A step declares one or the other, not both. Without either, one
submission finishes the work. The engine applies the rule once, when the step
opens. Ordinary work records `count` without asking the actor to choose. A
voting step records `count` or, if allowed, `note` or `veto`.

| Expression   | Meaning                                                   |
| ------------ | --------------------------------------------------------- |
| `one`        | One actor.                                                |
| `majority`   | More than half of the actors: 1 of 1, 2 of 3, 3 of 4.     |
| `all`        | Every actor counts.                                       |
| `count(n)`   | `n` different actors.                                     |
| `percent(p)` | `p` per cent of the actors, rounded up.                   |
| `min(a, b)`  | Planned. Standard CEL minimum, for example `min(2, all)`. |

- These rules work for ordinary work and for voting steps. The engine reads them
  itself. Other expressions, such as `min(a, b)`, wait for CEL (ADR-0056).
- Deployment refuses anything else, and `count(0)`, `percent(0)` and
  `percent(101)`, with `unsupported_completion` or `unsupported_quorum`.
- If a step has fewer actors than `count(n)` needs, it cannot open. The rule is
  not lowered (ADR-0017). Finishing the step before it, or starting the run, is
  refused with `too_few_actors`. Planned: the run parks instead.
- `StepActivated` records the actor list, the expression and the result.

## Voting steps

Each actor named for a voting step (`pw:quorum`) casts one vote: `count` or,
where `pw:note` or `pw:veto` allows it, `note` or `veto`. The round closes as
`ok` with the last count that the rule needs, and the step completes and
auto-advances. Until then the round stays open, unless a due date closes it (see
Escalation).

- By default, reaching quorum closes the round and cancels outstanding tasks.
  The round also closes when everyone has answered.
- With `pw:close`, reaching quorum does not end the round, and outstanding
  actors may still vote. It closes when a named person closes it (ADR-0129), or
  at its due date (ADR-0132). `GET /activations` lists the votes that wait for
  you.

A voting round opens when the voting step activates. Each actor may cast at most
one vote in that round.

| Vote    | Effect                                                                                                                                                                              |
| ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `count` | Counts toward quorum.                                                                                                                                                               |
| `note`  | An abstention, with an optional reason and no form values. No effect on quorum. Only where `pw:note` allows it.                                                                     |
| `veto`  | A block, with a reason and no form values. Recorded at once, but the round does not end. When the round closes, any block makes the outcome `veto`. Only where `pw:veto` allows it. |

- A submission carries the vote and any data the step asks for.
- A second vote from the same actor in the same round is rejected.
- Planned: a proxy vote (below) is an approval attributed to the actor, with the
  owner recorded as submitter.
- The close reason is `quorum`, `answered`, `manual_close` or `deadline`.
  Planned: a forced advance.
- When the round closes, any block makes the outcome `veto`. Otherwise it is
  `ok` with quorum, and `expired` without.
- Closing emits `ActivationClosed` with its reason and outcome, and with the
  person who closed it by hand.

**Proxy votes (planned).** Allowed only where `pw:proxy` is set. Today an
administrator can record a proxy submission where the step allows it (ADR-0083).
The record names the administrator in `submitted_by`, and sets `on_behalf_of`
and a reason. Planned: the process owner may cast a proxy vote (ADR-0041), only
for an actor in the open round who has not yet voted, with a reason. It is a
`TaskSubmitted` event with `submitted_by` set to the owner, `on_behalf_of` set
to the actor, and a source of `proxy`. Planned: the actor is notified.

**Forced advance (planned).** `pw:advance belowQuorum="true"` lets the process
owner close a round without quorum. The outcome is `forced`.

## Outcomes

When a step can end only as `ok`, its outgoing flow needs no annotation.

### Paths by outcome (ADR-0127)

A step with `pw:veto` can end as `veto`. A step with `pw:note`, `pw:close` or a
due date that closes it can end as `expired`, if it gets too few approvals. Put
an exclusive gateway directly after such a step, with a flow for `ok` and one
for `veto`:

```xml
<sequenceFlow id="f2" sourceRef="review" targetRef="reviewed"/>
<exclusiveGateway id="reviewed"/>
<sequenceFlow id="yes" sourceRef="reviewed" targetRef="publish" pw:outcome="ok"/>
<sequenceFlow id="no" sourceRef="reviewed" targetRef="draft" pw:outcome="veto"/>
```

- The flow for `veto` also takes a vote that falls short. To treat it
  differently, add a flow with `pw:outcome="expired"`.
- Either may lead to an earlier step, as here, or to the vote itself. The engine
  then sends the run back (see Reverts). No other flow may lead back.
- To bring paths together again, use an exclusive gateway without outcomes. A
  parallel gateway would wait for the path that the run did not take.
- The actors of the next step see who blocked or abstained, and why.
- See `examples/proposal-review/` and `examples/committee-decision/` for
  complete processes.

Deploy errors: `invalid_veto`, `invalid_note` or `invalid_close` for these
options on a step without `pw:quorum`, `invalid_close` also for an unknown
person, `unrouted_outcome` for an outcome without exactly one flow,
`invalid_outcome` for an outcome that the step before the gateway does not have,
`invalid_return` for a way back to something other than a step that is always
done before, `stuck_join` for a parallel gateway that could wait for ever,
`repeated_step` for paths that run at the same time and meet without a parallel
gateway, and `too_many_routes` for more than 64 ways through the process.

Planned: only the owner can terminate a run unless the current step explicitly
offers `terminate` to its actors. Planned: a step can offer `escalate` to its
actors (ADR-0029). Escalation by a due date is built (see Escalation).

| Task           | Outcomes                                                                                                                                                                      |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| User task      | `ok` (work complete), `veto` (blocked), `expired` (too few approvals, or no time left). Planned: `forced` where allowed. Planned: also `terminate` or `escalate` if declared. |
| Service task   | Planned: `ok`, `exhausted`                                                                                                                                                    |
| Boundary timer | None. It ends work as `expired`, and a vote with its result.                                                                                                                  |

Planned: gateways also route on CEL conditions.

## Due dates (ADR-0125)

To give a user task a due date, attach one boundary timer that does not end the
step:

```xml
<process id="proposal" pw:timeZone="Europe/Berlin">
  <!-- … -->
  <boundaryEvent id="review_due" attachedToRef="review" cancelActivity="false">
    <timerEventDefinition><timeDuration>P5D</timeDuration></timerEventDefinition>
  </boundaryEvent>
</process>
```

- `timeDuration` counts from when the step opens. Use weeks, days, hours and
  minutes, such as `P5D`, `P1W` or `P1DT4H`. Weeks and days are calendar days
  and keep the time of day. Months, years, seconds and fractions are refused.
- `timeDate` is a fixed local time, such as `2026-02-28 10:30`. It is the same
  for every run.
- Fixed times, weeks and days need `pw:timeZone` on the process.

Tasks, active steps and activations show the instant as `deadline_at`. Without a
strategy (see Escalation), nothing happens by itself when it passes. A step that
a revert reopens keeps its due date, so it may be overdue at once.

Deploy errors: `invalid_deadline` for a time that is malformed or that the
clocks skip, `duplicate_deadline` for a second timer on a step, and
`invalid_time_zone` for a missing or unknown zone.

## Escalation (ADR-0131)

A due date can have strategies. Each time it passes, the next one applies. Here,
management gets the step after five days. Two days later the step ends, and the
run continues on the path from the timer:

```xml
<boundaryEvent id="pay_due" attachedToRef="pay" cancelActivity="true">
  <extensionElements>
    <pw:escalation>
      <pw:assign source="participant" ref="management" within="P2D"/>
    </pw:escalation>
  </extensionElements>
  <timerEventDefinition><timeDuration>P5D</timeDuration></timerEventDefinition>
</boundaryEvent>
<sequenceFlow id="late" sourceRef="pay_due" targetRef="remind"/>
```

- `pw:assign` hands the step to a declared participant, or to the starter with
  `source="starter"`. `within` is the time that they get, written like
  `timeDuration`. The people before lose their tasks, and their answers no
  longer count. Several `pw:assign` apply one after another.
- `cancelActivity="true"` ends the step after the last handover, or at once
  without one. The timer then needs one outgoing flow. It may lead back, as any
  path without approval may. With `cancelActivity="false"`, the last people keep
  the step, and the timer has no outgoing flow.
- Each strategy applies once in a run. Undoing a revert also restores the
  strategies as they were before it. A step that a revert reopens stands as it
  did. If its time has passed already, a handover applies at once, but the step
  does not end by itself.
- A handover to nobody, or to fewer people than the step needs, is skipped.
- Between the due date and the strategy, answers are refused with
  `deadline_passed`.
- People who are declared only for a handover do not see the run before it.
- On a voting step, the timer can only close the vote (ADR-0132). Use
  `cancelActivity="true"` without `pw:assign` and without an outgoing flow. The
  vote ends with the answers there are, on its path for that outcome. Whoever
  has not voted counts as having abstained. It needs a path for `veto` or
  `expired`.
- See `examples/expense-claim/` for a complete process.

Deploy errors: `invalid_escalation` for an unclear strategy, for a timer that
ends work without a flow, or that does not end it and has one, for a flow or a
handover on a voting step, and `invalid_deadline` for a malformed `within`.

Planned: reminders, and people who join instead of taking over. Business-hours
calendars are not supported.

A task without a boundary timer stays open. That is not a failure, and nothing
requires an administrator to act on it.

## Task forms

Omit `pw:form` when the actor only needs to finish the task. In that case,
submit no form fields. Otherwise embed one JSON Schema 2020-12 object schema.
Set `maxLength` on string types and `maxItems` on array types. Use local
references of the form `#/$defs/name` with simple names. The checker rejects
cycles, external references, `$id`, `$dynamicRef` and other dialects.

The server treats null, empty strings and empty lists in top-level fields as
unanswered. Zero and false are answers. Validation errors identify fields
without returning their values (ADR-0032).

### Date suggestions (ADR-0113)

For a top-level string with `format: "date"` and `maxLength` of at least 10, use
`"default": "2028-02-29"` for a fixed date. For a relative date, set
`pw:timeZone="Europe/Berlin"` or another IANA zone on the process and use one of
these rules instead:

- `"x-pw-default-date": {"days_from_activation": 5}` adds five calendar days.
  Zero means the same day. Negative values subtract days. Use an integer between
  −365000 and 365000.
- `"x-pw-default-date": {"days_before_deadline": 2}` counts back from the local
  date on which the step is due. Zero means that date. Use an integer from 0
  to 365000. The step needs a due date.
- `"x-pw-default-date": {"next_weekday": "thursday"}` selects the first Thursday
  strictly after that day. Use the full English weekday in lower case.

Task forms use the date when the step starts. Start forms use the request date.
The actor can edit or clear the suggestion. If the client leaves the field out,
the engine stores the suggestion (ADR-0126).

### Times (ADR-0130)

A string field asks for a date, a time or both. The `format` decides which:

| `format`            | Value                                  | `maxLength` |
| ------------------- | -------------------------------------- | ----------- |
| `"date"`            | `YYYY-MM-DD`, such as `2028-02-29`     | 10          |
| `"time-local"`      | `HH:MM`, such as `09:30`               | 5           |
| `"date-time-local"` | `YYYY-MM-DDTHH:MM`, `2028-02-29T09:30` | 16          |

Times use the 24-hour clock and have no seconds. They are in the time zone of
the process, so a form with a time needs `pw:timeZone`. Without it, deployment
fails with `invalid_time_zone`. The engine stores the text and does not check
whether the clocks skip that time.

To suggest a time, use `"default": "09:30"`. To suggest a fixed date and time,
use `"default": "2028-02-29T09:30"`. A top-level `date-time-local` field can
suggest each part separately instead:

- `"x-pw-default-time": "09:30"` suggests the time.
- `"x-pw-default-date"` suggests the date. It takes the rules above, or a fixed
  date such as `"2028-02-29"`.

If the field has both, they form one suggestion, and the engine stores it if the
client leaves the field out. If it has only one, the client shows that part and
the person adds the other. The engine then stores nothing for a field that is
left out.

### Defaults and fixed values (ADR-0126)

A top-level `string`, `integer`, `number` or `boolean` field may carry a
`"default"`. It must fit the type, format and limits of the field. An
`x-pw-person` field cannot have one. Deployment refuses a wrong default with
`invalid_form` or `invalid_start_form`.

If a submission leaves the field out, the engine stores the default. If it sends
null or an empty string, the person cleared the field, and it stays unanswered.
The same applies to date suggestions.

`"x-pw-read-only": true` fixes a field to its default for every run. The default
must not be an empty string. The engine stores the default if the field is left
out or blank, and refuses any other value with the field code `read_only`.

`"x-pw-internal": true` asks the interface to fold the field away. It does not
hide the value from anyone, and validation ignores it.

### Links to external documents (ADR-0082)

For a link, use a string with `format: "uri"`. The engine accepts only an
`https` URL with a host. It refuses user names, passwords, backslashes, spaces
and control characters, and reports the field with the code `format`. The same
rule applies to `default`, `const` and `enum` values when you deploy. The engine
stores the URL as text and never opens it.

### Naming people (ADR-0092)

A top-level array of strings may draw its values from a declared participant
pool with `"x-pw-people": "<participant>"`. The pool is one declared
participant, a person or a group. Each value is the user ID of an active member
at submission. A string field may name one of those people with
`"x-pw-person": "<sibling array>"`. Its value must be in that array. Both
keywords are allowed only on top-level fields of a task form or a start form.

A later step may take its actor from such a required field:
`<pw:actor source="field" step="name_people" field="lead"/>`. An array field
gives all its people as actors, and a string field gives one. Anyone not in the
pool is refused with the field code `not_member`, and so is a lead outside the
people list. To pick one person, use an array with `"maxItems": 1` as the actor
field; no lead field is needed.

To use a people field of the start form, name the start event as the `step`:
`<pw:actor source="field" step="start" field="responsible"/>` (ADR-0110). The
engine checks the people when the run starts, and creates no run if it refuses
one. See `examples/assign-work/`.

A person named here becomes an appointee (ADR-0109): they see the run and get
its notices (ADR-0072, ADR-0092).

## Sharing checklist results

Inside a user task’s `extensionElements`, use
`<pw:input step="draft" field="summary"/>` to give its waiting actors access to
the named upstream field. To share a start form field, name the start event as
the `step` (ADR-0111). Access ends when the task closes. This does not prefill a
form. Each submitter can read their own submission, and the starter can read
the start values they wrote.

On the producing task, use
`<pw:deliverable field="report" recipient="starter"/>` to share a field with the
starter after the run completes. A declared participant name can replace
`starter`. For group participants, current active membership determines access.
Use declared top-level form fields only. An administrator or auditor needs the
same grant as anyone else (ADR-0066).

## Tasks

When a user task activates, the engine creates one task per actor, each with a
random, unguessable id. Planned: notifications carry that id. Any link to a page
is built by the interface that owns the page, never by the engine (ADR-0047).

- An interface reads `GET /api/v1/tasks/<task-id>`, which returns the form
  schema, inputs, labels, status and `head_seq`, which is the run version.
- Submit work with `POST /api/v1/tasks/<task-id>/submissions`. Include
  `head_seq`, the run version the form was rendered against, for optimistic
  concurrency. Send an `Idempotency-Key` header.
- Assignment is re-checked at submit time, so, once reassignment is built, it
  takes effect on the next request.
- The task API accepts only JSON with a custom request header, so a cross-site
  form cannot submit to it.

## Service tasks and retries

Planned. Deployment rejects `serviceTask` today. A service task calls a named
engine tool with inputs evaluated from run data. The engine performs it without
a human.

Each activation of a service task gets a stable idempotency key, derived from
the run id and the activation id. Every attempt sends that key. The external
service must honour it, or retries can repeat side effects such as a double
charge.

### Retry policies

A retry policy is a named, reusable object. A step selects one with
`pw:retry policy="..."`. Policies are deployed as their own versioned,
content-hashed documents.

At deploy time, the selected policy is copied into the definition. A run
therefore always uses the policy it started with, and changing a policy never
alters running work. The resolved policy is recorded in `StepActivated`.

A policy has these fields:

- `schedule`: a list of waits, such as `PT1M,PT5M,PT30M`, or an exponential form
  with `initial`, `factor` and `max`. The first attempt runs immediately. Each
  wait gives one further attempt.
- `jitter`: random variation applied to each wait. Default 0.1, meaning up to 10
  per cent.
- `timeout`: the limit on a single attempt. Default `PT30S`.
- `retry_on`: the error classes that are retried. Default `retryable`. Terminal
  errors are never retried.
- `park_interval`: how often a parked call is retried. Default `PT1H`.

The built-in policy `standard` is `PT1M,PT5M,PT30M` with jitter 0.1, a 30-second
timeout and an hourly park interval. That is four attempts in total.

```toml
[retry.payments-standard]
schedule = ["PT1M", "PT5M", "PT30M"]
jitter = 0.1
timeout = "PT30S"
park_interval = "PT1H"
```

Policies apply to webhook delivery too. A notification uses the same policy
type.

### Exhaustion

When a policy's schedule runs out, the step's `pw:onExhausted` is followed. It
names a step to route to, or `park`, which is the default. The step owns this
choice because the right fallback depends on the process, not the policy.

### Parking

A parked run is not failed. Its state is `Parked`, with one of these reasons:
`ServiceExhausted`, `ActorResolutionFailed`, `InvalidQuorum` or
`NoRouteAvailable`, or `OutcomeUnknown`.

- Parking records `RunParked`, and the starter is notified.
- A parked run is retried indefinitely, every `park_interval`. Actor resolution
  is retried on the same schedule, so an actor added to a group unblocks the
  step.
- When the cause clears, `RunResumed` is recorded and the starter is notified.
- A designer error that never clears keeps the run parked. The notification says
  what is needed. Nothing requires the change to happen.

The next scheduled attempt is recorded as `RetryScheduled` in the event log. The
next attempt is enqueued in the same transaction that records the retry, so an
active run always has a pending job. Pruning finished jobs therefore cannot
strand a run. No sweeper is needed (ADR-0030). Due dates are different: they
have no job. The server looks for overdue steps itself (ADR-0131).

### Job queue

Retries, escalations and notifications run as background jobs on PgQueuer. It
stores jobs in our PostgreSQL database and supports enqueueing in the same
transaction as our event writes. A crash therefore cannot leave an event without
its job, or a job without its event.

Celery was considered and rejected. Its broker is Redis or RabbitMQ, outside our
database, so enqueueing cannot share our transaction without a transactional
outbox relay. That adds infrastructure and failure modes we do not need.

Jobs carry the run id, activation id and attempt number. The queue delivers
work. The event log remains the record of what happened.

### Queue operations

Jobs live in queue tables. Events are the audit record. Administrators inspect
and clean the queue through the CLI. The commands do not drive progress, and the
engine does not depend on them. They require membership of `Administrators`.

| Command                                         | Purpose                                                                             |
| ----------------------------------------------- | ----------------------------------------------------------------------------------- |
| `pwk queue list [--state S] [--older-than AGE]` | Lists jobs with age, run, step, attempt count, next attempt and last error class.   |
| `pwk queue show <job-id>`                       | Shows one job, including its event references.                                      |
| `pwk queue prune --state done --older-than AGE` | Deletes finished job rows older than the age. Dry run by default. Requires `--yes`. |
| `pwk queue retry <job-id>`                      | Makes a waiting job run now.                                                        |
| `pwk queue check`                               | Lists active runs with no pending job. Reports only; changes nothing.               |

Pruning rules:

- Pruning never touches events. Attempt history is kept in `ServiceAttempted`
  events, so deleting queue rows loses no audit information.
- Pruning removes only finished jobs. A job belonging to an unfinished or parked
  run is never pruned. It is shown as live, and its next attempt is already
  scheduled in the queue.

### Unknown outcomes

Before each call the engine records `ServiceAttemptStarted`, with the attempt
number and idempotency key. If an attempt has started but no outcome is
recorded, the outcome is unknown (ADR-0042). This can follow a crash between the
call and the commit, or a database outage at that moment.

- The engine never re-calls the tool automatically for an unknown outcome.
- The run parks with reason `OutcomeUnknown`, and a reconciliation task is
  created for the step's named actor, or the starter if none is named.
- The actor either supplies the result, which completes the step, or confirms
  the call failed, which allows a new attempt under a new activation and key.
- The decision is recorded as an event. This is the only case in which a person
  must act on a service task.

## Notifications

Two channels are planned: email and webhook. Built so far is the webhook
channel, in one slice (ADR-0093), with retries (ADR-0094). Email is planned.

- A notification is written to an outbox table in the same transaction as the
  event that causes it, then delivered by a background job. This is the same
  pattern as service tasks. Built for webhooks.
- **Email** is planned. It is sent through a configured SMTP relay, and the
  message carries the task id and the step name (ADR-0047).
- **Webhook** is an HTTP POST whose body is a CloudEvents JSON envelope. The
  body is signed following the Standard Webhooks specification. Three headers
  carry the message: `webhook-id` (the delivery id), `webhook-timestamp`, and
  `webhook-signature`. The signature is HMAC-SHA256 over `id.timestamp.body`,
  using the per-webhook secret. Receivers reject timestamps more than five
  minutes from their clock, which stops a captured message being replayed later.
  Built.
- **Bearer token.** Every delivery is signed. A webhook can also send a static
  token in `Authorization`, for receivers that cannot check signatures. That is
  weaker. Both are sent over TLS only. Built (ADR-0112).
- **Headers and query parameters.** A webhook can add its own, for example a
  team name or an API key. Secret values are encrypted. Built (ADR-0112).
- **Answer.** The engine reads the status code and ignores the body. Point a
  webhook at an endpoint that answers at once, such as an asynchronous one. A
  delivery that takes longer than ten seconds fails and is retried, so a slow
  receiver can do its work more than once.
- **Retries** are built (ADR-0094). A transient failure is retried after one,
  five and thirty minutes, each within 10 per cent. A terminal failure is not.
  Each failure is recorded on its outbox row with an error class, and the job
  fails in the queue's log. `NotificationFailed` is planned.
- The webhook client refuses addresses in private, loopback and link-local
  ranges, after DNS resolution, to prevent server-side request forgery. The
  check runs when a webhook is saved and again at delivery, and the connection
  uses the checked address (T-21, ADR-0093). Built.
- Planned: `NotificationSent` and `NotificationFailed` events, which record the
  channel and a delivery id, and never the body. Until they exist, the outbox
  row is the delivery record.

### Webhooks

Definitions name the webhooks of the deployment (ADR-0112). System webhooks are
administrator subscriptions that receive system-log events (ADR-0043). The
system webhooks are planned.

- **Event types.** A declared webhook names the event types it receives, and
  optionally the steps (ADR-0112).
- **Scope.** Every definition can use a webhook, unless it is restricted to one
  definition. It applies to all versions, including running runs.
- **Payload.** Event metadata and payload as stored. Form values are never in
  the payload (ADR-0024).
- **Envelope.** CloudEvents 1.0. `type` is `prozesswerk.<EventName>`, `subject`
  is the run id, and `id` is `<run id>:<sequence number>`, so a receiver can
  de-duplicate. The top-level `seq` is the same sequence number, so a receiver
  can sort without parsing `id`.
- **Signing.** Standard Webhooks headers; receivers reject timestamps more than
  five minutes from their clock.
- **Delivery.** One job for each outbox row. A repeated job sends nothing once
  the row is `sent`. Each server process runs one delivery at a time. A failed
  attempt that may succeed later is retried after a wait (ADR-0094). A retried
  event can arrive after later events of its run, so arrival order is not
  sequence order. Receivers sort a run's events by `seq` and ignore a repeated
  `id`. Across several server processes that order is not guaranteed either.

An envelope for a `TaskSubmitted` event, with the `finance` webhook of `Draft`:

```json
{
  "specversion": "1.0",
  "id": "0f8c2a4e-6b1d-4c7e-9a3f-2d5b8e1c7a90:3",
  "source": "urn:prozesswerk:engine",
  "type": "prozesswerk.TaskSubmitted",
  "subject": "0f8c2a4e-6b1d-4c7e-9a3f-2d5b8e1c7a90",
  "time": "2026-12-22T12:00:00+00:00",
  "datacontenttype": "application/json",
  "process": "Draft",
  "webhook": "finance",
  "seq": 3,
  "data": {
    "schema_version": 1,
    "task_id": "5d2e7b10-3c4f-4a8e-b1d6-9e0f2a7c3b58"
  }
}
```

## Reverting and reopening

A revert sends a run back to a finished user task (ADR-0038, ADR-0124). It needs
a reason. A completed run reopens in the same way.

- The step and every step that follows from it are set aside, and the step opens
  again. Parallel branches that do not follow from it keep their results.
- Its actors are resolved again. Each one starts from their own earlier answers.
- The starter may go back to any finished step. Someone on an open step may go
  back to any step that leads to it. Whoever finished a step may take it back
  until a step directly after it is finished.
- Whoever sent the run back can undo that until someone works on a reopened
  step. An administrator can undo it later too. Only the latest revert can be
  undone.
- Planned, with service tasks: a revert that would pass a service task with
  `pw:reversible="false"` is refused, and the refusal names that task
  (ADR-0039). Reversible service tasks that run again get a new activation and a
  new idempotency key.

## Cancelling a run

An administrator can stop a running run (ADR-0087). The reason is required, and
`RunCancelled` records it with the administrator.

- The run status becomes `cancelled`. Cancellation is final in this version.
- Every waiting task of the run is cancelled, so nobody sees it as waiting.
- Submissions to the run are refused. A run that is not running cannot be
  cancelled again.
- Open activations stay in the log. No step of a cancelled run is shown as
  active.
- Nobody is notified of a cancellation yet.

An administrator can archive a completed or cancelled run with
`POST /runs/{id}/archive`. `RunArchived` records the archiving, and the run
status becomes `archived`. Archived runs leave the default run list and show
only with the `archived` filter. Archiving keeps every event, and the results
and deliverables of a completed run. An archived run cannot go back to an
earlier step (ADR-0087).

## Events and state

Each run has an append-only event log keyed by `(run_id, seq)`. A unique
constraint on that pair guards concurrent writers.

Each event records its type, payload, actor identity, session id, recorded time,
and definition version. Payloads carry a schema version. Ten event types are
written today: `RunStarted`, `StepActivated`, `TaskCreated`, `TaskSubmitted`,
`ActivationClosed`, `StepCompleted`, `RunCancelled`, `RunArchived`, `RunRenamed`
and `RunCompleted`. Rows marked Planned are not written yet.

| Event                    | Recorded when                                                                                                                                                                                                                                   |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DefinitionDeployed`     | A definition version is stored. It goes to the system log, not to a run.                                                                                                                                                                        |
| `ProcessArchived`        | An administrator archives a process. It goes to the system log (ADR-0128).                                                                                                                                                                      |
| `ProcessRestored`        | A deployment restores an archived process. It goes to the system log (ADR-0128).                                                                                                                                                                |
| `RunStarted`             | A run starts. Records the starter and the people picked in the start form (`named`, ADR-0110).                                                                                                                                                  |
| `StepActivated`          | A step activates. Records its parent activation, the participant if the step has one, the actor set, the completion expression and result, the due date if the step has one, and the position of the strategy that waits for it (`escalation`). |
| `TaskCreated`            | A user task gets its id.                                                                                                                                                                                                                        |
| `TaskSubmitted`          | An actor submits work (`count`). Records `submitted_by` and `source`. An administrator's proxy submission also records `on_behalf_of` and `reason`. A block (`veto`) records its `reason`, and an abstention (`note`) may.                      |
| `TaskReassigned`         | Planned. An administrator changes the actors on an open task. Records who changed it, the actors removed and added.                                                                                                                             |
| `ActivationClosed`       | A user step closes. Records reason and outcome. Reasons: `completion`, `quorum`, `answered`, `manual_close`, `deadline`. Outcomes: `ok`, `veto`, `expired`. Planned: the reason `forced`.                                                       |
| `StepCompleted`          | A step completes. Records the activation id, the output, and the activations it caused.                                                                                                                                                         |
| `EscalationFired`        | A due date passed. Records the `action` (`assign`, `end`, or `none` if no strategy is left) and the `position` of the strategy (ADR-0131).                                                                                                      |
| `ServiceAttemptStarted`  | Planned. Before each call. Records the attempt number and idempotency key.                                                                                                                                                                      |
| `ServiceAttempted`       | Planned. A service attempt ends, with outcome and error class.                                                                                                                                                                                  |
| `ServiceCompleted`       | Planned. A service call succeeds.                                                                                                                                                                                                               |
| `UnknownOutcomeResolved` | Planned. A reconciliation task is answered: the result is supplied, or the call is confirmed failed (ADR-0042). Records the actor and the decision.                                                                                             |
| `RetryScheduled`         | Planned. A retry is queued, with its time.                                                                                                                                                                                                      |
| `RunParked`              | Planned. A run parks. Records the reason.                                                                                                                                                                                                       |
| `RunResumed`             | Planned. A parked run resumes.                                                                                                                                                                                                                  |
| `NotificationSent`       | Planned. A notification is delivered. Records channel and delivery id.                                                                                                                                                                          |
| `NotificationFailed`     | Planned. A notification exhausts its retries.                                                                                                                                                                                                   |
| `RunReverted`            | A run went back. Records the target, the steps set aside with it, the reason and whether the run was complete. If a blocked step caused it, names that step, and has no actor or reason.                                                        |
| `RevertUndone`           | The latest revert was undone. Records its sequence number, the steps whose newer work was set aside, and the reason.                                                                                                                            |
| `RunCancelled`           | An administrator cancels a running run. Records the reason and the administrator (ADR-0087).                                                                                                                                                    |
| `RunArchived`            | An administrator archives a completed or cancelled run (ADR-0087).                                                                                                                                                                              |
| `RunRenamed`             | The starter gives the run a new name. Records the name (ADR-0102).                                                                                                                                                                              |
| `RunCompleted`           | Every path has reached an end event. Records those end events.                                                                                                                                                                                  |

Current state is a fold over the log. Projections such as `task`, and planned
`run_state` may be materialised for queries. They are rebuildable and are never
the source of truth.

### Determinism rules

- Transitions are pure functions of the pinned definition and the events.
- Time is an input. The current time, timers and deadlines enter the log as
  events with a timestamp. Replay never reads the wall clock.
- Service call results are recorded. Replay uses the recorded result and never
  calls the tool again.
- Planned, with CEL (ADR-0056): expressions are evaluated at activation or on
  events, and the result is recorded. If CEL reaches its iteration limit, report
  an evaluation error. Do not retry the same expression with unchanged inputs.
  The engine can yield between committed automatic transitions, not inside an
  expression (ADR-0056).

### Sensitive data

Form data are stored in a separate data table. Service results are planned.
Events reference data records by id and store field names and types. Planned: a
hash of each value.

Planned: if a data record is missing, the event is read as redacted. The event
remains valid, its references show as redacted, and its hashes remain. Nothing
else fails.

Replay is a debugging tool, not an audit guarantee. It reproduces a run only
while the data it needs still exists. Planned: if a replay needs a redacted
value, it stops and reports the missing record. It does not guess.

The audit trail is the event log itself. Planned: it stays complete and readable
after redaction. Completion thresholds, voting quorums and resolved actor sets
are recorded in their events, so the record of who was asked and who decided
survives redaction.

Retention and erasure policy is deferred. The reference design is what lets it
be added later without touching the event log.

### Immutability

The application database role has no `UPDATE` or `DELETE` on the event table. A
hash chain over events can be added later for tamper evidence.

### Schema versioning

Each event type has a schema version in its payload. Readers handle every
version ever written.

## Non-goals for this version

- Full BPMN 2.0 execution, and the element types outside the subset.
- Message and signal events. Timer boundary events are supported for due dates
  and escalation.
- Sub-processes, call activities and loops.
- Notification channels other than email and webhook.
- Automatic definition migration.
- Delegation of votes to standing deputies (deferred).
- Retention and erasure policy for form data. Redaction of missing data is
  supported.
