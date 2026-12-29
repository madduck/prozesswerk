# prozesswerk

![Prozesswerk logo](assets/logo_cogs.svg)

Prozesswerk coordinates work that depends on other people’s tasks. A process is
a shared checklist with rules about who can act and which tasks must finish
before the next one starts.

## Team sign-off

Jane submits a draft. Mary and Ben both get a sign-off task. When Mary signs
off, Prozesswerk cancels Ben’s task. Joe and Alice can then work in parallel.
Emily gets the final task only when both finish.

The [example bundle](examples/team-signoff/) calls Mary and Ben’s group Finance.
The process designer chooses the group. The sign-off needs one person, not a
vote. The [end-to-end test](tests/golden/test_team_signoff.py) shows each action
and the resulting history.

## What works today

The REST API and command-line interface (CLI) support checklists with individual
tasks, shared tasks, parallel branches and optional forms.

- Designers and administrators deploy a BPMN process diagram as a plain `.bpmn`
  file, or with its files as a ZIP bundle. A change creates a new version.
  Existing runs keep their original version. `pwk definitions validate` checks a
  file without deploying it.
- Administrators can archive a process that is no longer used, in all its
  versions, with `pwk definitions archive NAME`. Nobody can start it then, and
  runs in progress continue. `pwk definitions list --archived` shows archived
  processes. Deploying a process again restores it.
- A process can name a Lucide icon with `<pw:icon name="clipboard-check"/>`. The
  definition returns it as `icon`. Werkbank shows it in its start lists.
- In Werkbank, the separate browser interface, designers and administrators can
  draw a process, set its participants, steps and forms, and deploy it. Forms
  have a visual designer, or are edited as JSON Schema text. Templates and
  assets still need a ZIP bundle.
- An authorised starter starts a run from the latest version. A start form can
  collect kickoff values and choose the first actor. Starters can list the
  definitions they may start. Each actor can list their waiting tasks, inspect a
  form and submit work.
- A date field can suggest a fixed date, a number of days from the start of a
  step or the next weekday. See
  [date suggestions](docs/processes.md#date-suggestions-adr-0113).
- A form can ask for a time of day, alone or with a date, in the time zone of
  the process. The date and the time can each have a suggestion. See
  [times](docs/processes.md#times-adr-0130).
- A form field can have a default, or be fixed to one value for every run. See
  [defaults and fixed values](docs/processes.md#defaults-and-fixed-values-adr-0126).
- A starter can name people from a group in the start form or in a task form,
  and a later step can go to one of them. The people named can see the run and
  get its notices.
- A step can show its actor the start form values that the designer chose to
  share with it.
- A person declared for a step that is still ahead, or a member of a group or of
  a people list declared for one, sees the running run before that step opens
  (ADR-0106). Deactivated accounts do not. A people list names chosen people,
  not a group (ADR-0115).
- Everyone who can see a run sees its finished, open and coming steps, who has
  done each step and who it waits on. `pwk runs activations RUN_ID` shows it.
- Each person can store their language with `pwk auth set-locale`. Interfaces
  can read it; the engine does not translate anything yet. An interface can also
  keep its own settings for a person on the server.
- PostgreSQL stores progress between requests and across server restarts. The
  starter, auditors and administrators can read the ordered history of a run.
- Auditors and administrators can use `pwk runs replay RUN_ID` to compare the
  stored state with the state rebuilt from the definition and events. Replay
  reports differences without changing the run.
- A run can go back to a finished step, with a reason. The steps that follow
  from it are undone, other branches stand, and nothing is deleted. The person
  who did it can undo it until someone works on it, and administrators can do so
  later. See `pwk runs revert` and `pwk runs undo-revert`.
- Administrators can cancel a running run, giving a reason with
  `pwk runs cancel RUN_ID --reason`. A cancelled run accepts no more work, and
  its waiting tasks disappear from every worklist. Administrators can archive a
  completed or cancelled run with `pwk runs archive RUN_ID`, which hides it from
  the default list. `pwk runs list --archived` shows archived runs, and
  `--status` keeps only running, completed or cancelled ones.

See [Running a checklist today](docs/api.md#running-a-checklist-today) for the
request sequence. The running server lists its routes and request formats at
`/openapi.json`. The [API reference](docs/api.md) also describes planned routes.

## Current limits

A step finishes when one, a majority, a fixed number, a percentage or all of its
people have submitted. The same rules apply to steps that ask for votes. A vote
can also be blocked, which leads to a different path or back to an earlier step.
People can abstain, and a named person can close the vote. Use separate parallel
steps when people must do different tasks.

A named person must still be active when the form is submitted or the run
starts. A step's members are fixed when the step starts (ADR-0017), so a later
group change does not reassign it.

The engine stores form values separately from the event history. Configure a
[separate reader](docs/operations.md#postgresql-roles) to retrieve your own
submissions and fields shared with you using `pwk runs deliverables RUN_ID`. The
example uses text, not file uploads. A WebSocket, or `pwk runs watch`, tells you
when a run you take part in changes. Webhooks send signed CloudEvents to HTTPS
endpoints. Designers and administrators manage them with `pwk webhooks`, and
several definitions can share one. A definition can limit them to chosen steps.
A transient failure is retried at one, five and thirty minutes, then the event
is marked failed (ADR-0094). A retried event can arrive after later ones, so
receivers sort by `seq`. Webhooks need the secrets key ring,
`PROZESSWERK_WEBHOOKS_*` (ADR-0096), but no identity provider (ADR-0093). Email
notifications and service retries are planned.

Work that nobody does in time can go to other people, or end so that the run
continues on another path (ADR-0131). The
[expense claim example](examples/expense-claim/) shows it. A due date can also
close a vote (ADR-0132). There are no reminders.

## Getting started

Use Python 3.11 or later and PostgreSQL. Configure OpenID Connect, local login
or both. Before deployment, the people and groups named in the definition must
exist. The administrator bootstrap command creates the first local
administrator. Sign in as that administrator to create the example team. With
local login enabled, run `pwk users create jane` and repeat for `mary`, `ben`,
`joe`, `alice` and `emily`. The CLI prompts for each password.

Use `pwk groups create Designers` and `pwk groups create Finance` to create the
two groups. Get the user IDs with `pwk users list`. Run
`pwk groups add USER_ID Designers` for Jane and `pwk groups add USER_ID Finance`
for Mary and Ben separately. Jane can now deploy and start the example. If you
bootstrapped Jane herself, skip creating her account.

- [Operations](docs/operations.md) covers database roles, migrations, server
  configuration and login.
- [Run in containers](docs/operations.md#run-in-containers) covers the engine
  and its database with Docker Compose. Werkbank’s repository adds the browser
  interface and a proxy, so one command starts everything.
- [Repository setup](docs/repository-setup.md) explains how to prepare a
  checkout and run the tests. For a disposable team, follow the
  [development database instructions](docs/repository-setup.md#run-the-example-team).
- [Contributor instructions](AGENTS.md) describe how to change the project.

For a browser client, serve the UI and API under one HTTPS origin by default. A
development proxy can forward `/api/v1/` to the engine. For a sibling host,
configure [trusted browser origins](docs/operations.md). A UI on
`http://localhost` can be trusted the same way, with its exact origin and port,
when the development flag `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is on (see
[operations](docs/operations.md#development-flag)). Session cookies stay on the
engine host.

## Design and plans

The [glossary](docs/glossary.md) defines the terms in the
[process specification](docs/processes.md). The
[user stories](docs/user-stories.md) describe the intended behaviour. The
[implementation plan](docs/implementation-plan.md) tracks the work, and the
[decision records](docs/decisions/) explain the design.

## Licence

Distributed under the terms of the MIT license.

🤖
