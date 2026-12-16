# prozesswerk

![Prozesswerk logo](assets/logo_cogs.svg)

Prozesswerk coordinates work. A team can use it as a shared to-do list where one
task depends on another task or its deliverable. Independent tasks can run in
parallel. A team can also run a vote, but ordinary work needs no ballot.

Think of a shared to-do list with rules. First Jane writes a draft. Then someone
from Finance signs it off. Then Joe and Alice each do their own task, at the
same time. Then Emily submits the final version. prozesswerk makes sure each
person gets their task when it's their turn, and it keeps a record of what
happened. Finance is just the group this example names. A publishing team could
ask any editor to check a draft before a designer lays it out.

**Status:** the API and CLI can deploy and run ordinary checklists with parallel
work, shared tasks and optional forms. The team sign-off example runs against
PostgreSQL in the test suite. For setup see `docs/operations.md`. For the
supported requests see `docs/api.md` and the running server’s `/openapi.json`.
The remaining features below describe the intended product.

## What it does

- Runs a process defined as a BPMN diagram, with the email templates and forms
  it needs.
- Gives each person the tasks they are responsible for, and only those.
- Lets a step need one person, one of a group, or several people, where that
  matters.
- Keeps a complete, ordered record of everything that happened in a run.
- Sends email when a task is waiting, and can call webhooks when things happen.
- Lets a designer say what happens when nobody acts in time: a reminder, a new
  person, or another step.
- Retries calls to outside services, and waits for a person when it cannot tell
  whether a call worked.

## An example

The team sign-off process is in `examples/team-signoff/`. The test in
`tests/golden/test_team_signoff.py` describes a full run, step by step, with the
time of each action.

## Who does what

- **Designers** write processes and deploy them.
- **Starters** start runs.
- **Actors** do the tasks they are given.
- **Administrators** manage users, groups and the server.
- **Auditors** read the history of a run.

## What you need

- PostgreSQL. It is the only database we support.
- Python 3.11 or later, for the engine and the command-line tool.
- An identity provider that speaks OpenID Connect, such as Authentik. Local
  accounts can also be turned on, for when the identity provider is not
  available.

## Where to read more

- `docs/glossary.md` explains the terms used throughout.
- `docs/processes.md` explains how processes, steps and runs behave.
- `docs/user-stories.md` lists what each part must do.
- `docs/api.md` lists every route in the API.
- `docs/operations.md` covers deployment, configuration and backups.
- `docs/decisions/` records why things are the way they are.
- `AGENTS.md` is for contributors and for coding agents.
- `docs/repository-setup.md` sets up a new working copy of the repository.

## Licence

Distributed under the terms of the MIT license.

🤖
