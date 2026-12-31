# User stories

Status: draft. Each story has acceptance criteria. A story is done when every
criterion has a test. Stories refer to specs by name: `auth` is `docs/auth.md`
and `processes` is `docs/processes.md`.

Story IDs are stable. An ID is `US-<AREA>-<NN>`, where the area code names the
section and the number is never reused. Do not renumber when stories are added
or removed: add the next number in the area, and mark a dropped story
`Withdrawn` rather than deleting it, so references stay valid.

US-RUN-13 illustrates the basic process: people finish dependent tasks and
produce a deliverable. A team can use that process without a vote. The stories
about voting apply only where a definition asks for votes (ADR-0062).

Roles:

- **Designer:** writes and deploys process definitions.
- **Actor:** a person who completes user tasks.
- **Starter:** a person who starts a run. Often also an actor.
- **Administrator:** a member of the `Administrators` group. Administrators can
  act, but the engine never depends on them.
- **Auditor:** reads the history of runs. Cannot act.
- **Operator:** runs and maintains the server and CLI.

## Authentication and access

**US-AUTH-01. Single sign-on.** As an actor, I log in once through the company
identity provider and see no separate login screen, so I can act on steps
straight away.

- Given OIDC is the only enabled method, `GET /auth/login` redirects to the
  identity provider without an intermediate page.
- Given I am already logged in, I can open a task without a login prompt. The
  interface that shows it is specified separately.
- An HTTP callback is valid only for `localhost`, and only while the development
  flag `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is on (ADR-0068, ADR-0095).

**US-AUTH-12. Failed single sign-on.** As someone whose sign-in fails or who
cancels it, I return to the interface I came from and learn what happened, so I
can try again.

- The interface learns whether I cancelled, the sign-in was refused, the
  provider was unavailable or the attempt expired. It learns no more than that
  (ADR-0122).
- The engine leads back only to an address that it checked when I started.
- An interface that names no address gets a problem response instead.

**US-AUTH-02. Choosing a login method.** As a local account holder, I choose my
login method, so I can sign in when the identity provider is unavailable.

- `GET /auth/login?all=1` shows OIDC and the local form when local auth is
  enabled.
- With local auth disabled, the page shows OIDC only and the local endpoint
  returns 404.
- Before I sign in, `GET /auth/methods` reports which methods are enabled and
  the password minimum, without a token.

**US-AUTH-03. Group membership follows the identity provider.** As an actor
whose group membership changes in the identity provider, my access changes at my
next login or refresh.

- After I am removed from a group in the identity provider, my next refresh
  removes the matching `oidc` memberships.
- My `local` memberships are unaffected.

**US-AUTH-04. Session revocation.** As an administrator, I end all of a user's
sessions at once, with a reason, so a compromised account stops working quickly.

- The revocation is recorded in the system log with my identity and the reason
  (ADR-0046).
- After revocation, the user's refresh fails.
- Access tokens already issued remain valid for at most 5 minutes.
- Only members of `Administrators` may revoke.

**US-AUTH-05. CLI login.** As an operator, I log in to the CLI with the device
flow. The CLI never stores identity provider tokens.

- The CLI stores only the engine refresh token, in a file readable only by its
  owner.
- On a terminal with `xdg-open` installed, the CLI offers to open the login page
  for me.
- If device flow is unavailable, the CLI falls back to the loopback redirect.
  Planned: the loopback exchange is not implemented yet (ADR-0011).

**US-AUTH-06. Account deactivation.** As an administrator, I deactivate an
account that must no longer sign in, so a leaver cannot act with it.

- The change, its reason and my identity are recorded in the system log as
  `UserDeactivated`.
- The user’s open sessions end in the same transaction, and refresh fails for
  them.
- The change is refused with 409 while the account holds waiting tasks. I
  reassign those tasks first.
- The change is refused with 409 for the last active administrator with an
  enabled login method.
- Only members of `Administrators` may deactivate an account.

**US-AUTH-07. Changing a local password.** As an account holder, I change my
local password, and as an administrator I set one for an account, so people can
recover access without an identity provider.

- I give my current password to change my own, and the login limits apply to
  wrong attempts.
- The new password has at least the configured minimum length, 12 characters by
  default. Account creation and administrator-set passwords use the same
  minimum.
- The change ends the account’s other sessions. My current session stays signed
  in.
- An administrator can set another account’s password without the current one.
  The change ends all of that account’s sessions.
- The change is recorded in the system log as `PasswordChanged`.
- A retry with the same key does not change the password again.

**US-AUTH-08. Account reactivation.** As an administrator, I reactivate a
deactivated account, so a returning person can sign in again.

- The change is recorded in the system log as `UserReactivated`, with my
  identity.
- The account can sign in again. Sessions ended by deactivation stay ended.
- Only members of `Administrators` may reactivate an account.
- Reactivating an active account changes nothing and records nothing.
- A retry with the same key returns the first response and does not repeat the
  change.

**US-AUTH-09. Changing a display name.** As an account holder, I change the
display name of my local account, and as an administrator I change it for any
local account, so the name people see is correct.

- The name is trimmed and must have 1 to 255 characters. It may not contain
  control or invisible formatting characters.
- Identity-provider accounts cannot be renamed here.
- The change is recorded in the system log as `DisplayNameChanged`.
- A retry with the same key does not rename again.

**US-AUTH-10. Choosing my language.** As an account holder, I store my language
once, so every interface I sign in to can use it.

- I can set, change and clear the language of my own account only.
- The value is a language tag such as `de` or `de-CH`. Anything else is refused.
- My language is null until I choose one.

**US-AUTH-11. Keeping interface settings.** As an account holder, I find my
settings for an interface again in another browser, so I do not have to set them
twice.

- An interface can store, change and remove single settings. Changes from two
  open windows to different settings are both kept.
- I can read and change only my own settings. Each interface has its own.
- A change past the size limit, or for too many interfaces, is refused and
  changes nothing.

## Designing processes

**US-DES-01. Deploying a definition.** As a holder of the deployment privilege,
I deploy a BPMN file and get either a version or a precise error, so I can fix
mistakes before any run runs.

- Deploying the content of the latest version returns that version.
- Deploying the content of an older version makes it the latest, as a new
  version.
- Deploying changed content creates a new version.
- An element outside the supported subset is rejected, and the error names the
  element and its location.
- A single path for success needs no annotation if no other forward outcome is
  possible. Otherwise each possible outcome needs an explicit route.
- A completion or quorum rule of `count(0)` or `percent(101)` is rejected at
  deploy time.

**US-DES-02. Designing a form.** As a designer, I describe the data an actor
submits in JSON Schema, so the form and its validation come from one source.

- A task without a form can finish without input. Reject unexpected form fields.
- A submission that fails the schema is rejected, naming the failing field.
- The UI renders the form from the schema, with no process-specific code.
- I can suggest a fixed date, a calendar offset or the next weekday. Everyone
  sees the same suggestion for one activation. A start form uses the request
  date. The actor can change or clear the suggestion.
- I can ask for a date, a time in hours and minutes, or both, and suggest each
  part separately. Times are in the time zone of the process, and the form names
  it. A process without a time zone cannot ask for a time (ADR-0130).

**US-DES-03. Changing a process.** As a designer, I deploy a changed process
without affecting runs already running.

- A run already in progress keeps the version it started with, and is never
  moved.
- New runs use the latest version.
- Migration of runs already in progress is out of scope for now (ADR-0014).

**US-DES-04. Designing escalation.** As a designer, I say what happens if work
stays open too long: other people take over, and in the end the run goes on
without it.

- A deadline is a calendar time in a named time zone. An unknown zone is a
  deploy error.
- I list strategies. Each applies once in a run, one after another, and records
  `EscalationFired`. So a run cannot go round for ever.
- Other people get the step with a due date of their own. They can be people
  whom no other step names, and they see the run from then on.
- If the step ends, the run follows the path that I draw from the clock.
- A step never ends before someone had time for it, for example after a revert.
- Once the time has passed, answers are refused until the strategy has applied.
- A task with no escalation stays open and is not treated as a failure.
- Planned: a reminder (ADR-0131).

**US-DES-05. Designing retries.** As a designer, I choose a named retry policy
for a service task, so a flaky external system does not stop the process.

- A step references a policy by name, and the policy is copied into the
  definition at deploy time.
- Changing a policy does not affect runs already running.
- The built-in `standard` policy makes four attempts, with waits of one, five
  and thirty minutes between them.

**US-DES-06. Writing notification emails.** As a designer, I write the email a
step sends, as a template in the process bundle, so the wording travels with the
process.

- A template may use only the placeholders its step declares.
- A template with an undeclared placeholder fails at deploy, naming the template
  and the placeholder.
- Templates are plain text. Values are inserted as text, and a line break in a
  value cannot add a header to the email.
- Form values cannot appear in an email, so redacted data cannot leak through
  one.

**US-DES-07. Declaring webhooks.** As a designer, I declare the webhooks my
process sends and the events each receives, without choosing any URL, so the
process can run in any deployment.

- A declared name and its event types are versioned with the process.
- I can limit an event to one or more steps. The webhook then receives nothing
  about the other steps (ADR-0112).
- Changing where a webhook goes does not require a new version.

**US-DES-08. Declaring actors.** As a designer, I declare who a process can
involve, as named people and groups, so the set of possible actors is visible
before any run starts.

- Steps refer to declared participants by name. A step naming an undeclared
  actor fails at deploy.
- A kickoff can only choose from the declared participants.
- Reassignment during a run cannot add anyone outside the declared participants.
- A form may draw people from a declared participant pool, and a later step may
  take its actor from a required field of an earlier step (ADR-0092).

**US-DES-09. Choosing participants from a list.** As a designer, I pick a
participant from the people and groups that exist, by typing to filter a list,
so that I do not mistype a username or group name.

- The list shows active accounts only, unless the request asks for deactivated
  accounts too.
- The list shows no sign-in or session data.

**US-DES-10. Naming several people.** As a designer, I name a list of chosen
people as one participant, without a group, so that a step goes to exactly those
people.

- Every listed person must exist at deployment. An unknown person fails the
  deployment.
- Each active listed person takes the steps that name the list, and may start a
  run if the list is the start rule.
- The list does not follow later changes to any group (ADR-0115).

**US-DES-11. Naming a process icon.** As a designer, I name an icon for my
process, so that people recognise it in the interface.

- A process may name one icon by a Lucide name. Without a name, it has no icon.
- A malformed icon name fails the deployment with `invalid_icon`.
- The definition shows the icon name, so the interface can draw it (ADR-0121).

**US-DES-12. Setting a due date.** As a designer, I say when a step is due, so
people know when it should be done.

- The due date is a time after the step opens, or a fixed date and time.
- A malformed time, an unknown zone or a calendar time without a zone is a
  deploy error.
- Nothing happens by itself when the time passes, unless I say so (US-DES-04).
- A form can suggest a date some days before the step is due.
- A step that is reopened stays due when it was first due.

**US-DES-14. Choosing the path by outcome.** As a designer, I draw where a run
goes when a step is approved and when it is blocked, so rejected work is revised
or ends.

- A step that can be blocked has one path for each outcome. A missing or
  impossible one is a deploy error.
- Paths can meet again, end the run or, for a block, lead back to a step that is
  always done before.
- A process that could get stuck or do a step twice is refused (ADR-0127).

**US-DES-15. Shaping a vote.** As a designer, I decide whether people may
abstain, who closes the vote, and where the run goes if there are too few
approvals.

- Each option is off unless I choose it, and needs a voting step.
- A vote that falls short takes the path for a block unless I draw another.
- That path may lead to the vote itself, which then starts again (ADR-0129).
- I choose whether the due date closes the vote. Whoever has not voted by then
  counts as having abstained (ADR-0132).

## Running processes

**US-DES-13. Setting and fixing values.** As a designer, I give a field a
default or fix it to one value for every run, and I fold away fields that people
need not see, so the form shows only what matters.

- A field can have a default that fits its type and limits. A deployment with a
  default that does not fit fails with `invalid_form`.
- A read-only field needs a default that is not empty.
- A field marked internal can be shown in a folded section. Its value is still
  stored and returned (ADR-0126).

**US-RUN-01. Starting a run.** As a starter, I start a run of a definition and
receive its id, so I can follow it.

- Only a caller permitted by the definition's start rule may start it
  (ADR-0035).
- The start request may include kickoff data. If the definition declares a start
  form, the data is validated against it (ADR-0036).
- The first step's actor is always present. A start form may let the starter
  choose it from the declared participants (ADR-0079), or the definition may
  hardcode it. An unresolvable first actor fails the start request, and no run
  is created (ADR-0036). A step may also name the starter as its actor
  (`source="starter"`, ADR-0092).
- `RunStarted` records the starter, the pinned definition version and any
  accepted kickoff data.
- The first step activates, and its tasks are sent to its actors by
  notification.

**US-RUN-02. Completing a step as one of several actors.** As an actor, I open
my task from the link, provide or check the data, and submit, so the process
moves on.

- The task page shows the form if present, the deadline and the run version. If
  a previous submission exists, the form is prefilled from it (US-RUN-09).
- Each actor submits at most once per activation. A later submission from the
  same actor in the same activation is rejected, with a message that a
  submission was already received (ADR-0037).
- A submission that fails validation is returned with the failing fields and is
  not recorded.
- A valid submission records `TaskSubmitted` and marks the task `submitted`.
  When the work is done, `ActivationClosed` records `completion` and the step
  advances.
- The designer can require one assigned person, any group member, everyone or a
  specified number of distinct actors. Finishing one step cannot satisfy a
  different branch’s requirement.

**US-RUN-03. Approving with quorum.** As a designer, I require a majority of a
group to approve, so no single person decides alone.

- For a group of five with `majority`, the step completes on the third approval
  and not before.
- An actor who approves twice is counted once.

**US-RUN-04. Data agreement.** Withdrawn. Compare mode is removed (ADR-0040).

**US-RUN-05. Collecting data from several people.** As a designer, I collect
each actor’s input separately, so downstream steps can see who said what.

- In collate mode, the step output is a map keyed by actor id, sorted by id.
- Each submission is a separate event. The actors need not approve anything.

**US-RUN-06. Abstaining.** As an actor, I abstain from a vote, so that my doubts
are recorded without blocking the step.

- I can abstain (`note`) where the step allows it. A reason is optional.
- An abstention does not change how many approvals are needed. If everyone has
  answered and there are too few, the vote falls short.
- Blocking is described in US-RUN-29.

**US-RUN-29. Blocking a step.** As an actor, I block a step with a reason, so
the run takes the path for that instead of going on.

- I can block only where the step allows it, and must say why. I fill in no
  form.
- The others can still answer. The step ends when enough have approved or
  everyone has answered. One block is enough for the outcome.
- If the path leads back, the earlier step opens again for its actors.
- Whoever acts next reads who blocked and why. So do the starter, auditors and
  administrators. Webhooks do not get the reason.
- A completed run shows the name of the end point that it reached.

**US-RUN-07. Routing on data.** As a designer, I send a run down different paths
depending on submitted data.

- A sequence flow with a CEL condition is followed only when the condition is
  true.
- With no matching flow and no default, the run parks with reason
  `NoRouteAvailable`, and the starter is notified.

## Service tasks and recovery

**US-RUN-10. Confirming after quorum.** As a designer, I require a named actor
to confirm a decision after quorum, and I want the other actors to keep their
chance to vote until then.

- Outstanding actors may still vote after quorum is reached.
- The vote ends only when a person named by `pw:close` closes it. They see how
  it stands and how people voted.
- If they close it early, it falls short, unless someone blocked it.
- If someone has voted since they looked, they are told to look again.
- If its due date passes first, the vote can close by itself (US-DES-15).

**US-RUN-11. Proxy votes.** As the process owner, I record a vote on behalf of
an actor who is unavailable, with a reason, so the process can continue.

- Allowed only where the step declares `pw:proxy`.
- Only for an actor in the open round who has not yet voted.
- The vote records both me and the actor. The actor is notified.

**US-RUN-12. Advancing below quorum.** As the process owner, I close a round
without quorum, so the process can continue when the designer allows it.

- Allowed only where `pw:advance belowQuorum="true"`. The default is not
  allowed.
- The outcome is `forced`, and the reason is recorded.

**US-RUN-13. Working through a team checklist.** As a team member, I follow a
process of ordered steps, parallel work and a sign-off, so each person knows
when their part is due and the deliverable is only submitted when everything
before it is done.

- Each step is offered only to its actors, and only after the steps before it
  are complete.
- Parallel tasks for different people can be completed in any order, and the
  next step waits until all of them are complete.
- A sign-off by one member of a group completes that step for the group. The
  other members’ tasks close. The group name comes from the definition.
- Nobody has to cast a vote to complete the checklist.
- The final submission is recorded with its form data, and the run completes.
- The example process in `processes.md` is the golden test for this story.

**US-RUN-14. Seeing what a run waits on.** As someone who can see a run, I see
each open step with its name and the people it still waits on, so I know who or
what holds up the run without opening each task.

- The same people who can see the run see this. It gives nobody access to a run.
- Each open step shows its ID, its name from the pinned definition and when it
  is due, if it has a due date.
- Each person the step still waits on is shown by ID and display name only.
- People who have finished are not on this list. The progress of the run names
  them (US-RUN-26).
- The run list shows the same information, so a client needs one request.

**US-RUN-15. Completing a step for an absent person.** As an administrator, I
record a submission for a person who is unavailable, with a reason, so the run
can continue.

- Allowed only where the step declares `pw:proxy`.
- The task must be waiting and assigned to someone other than me. I cannot
  record my own task this way.
- If the form asks for people, I choose from the same list as the assigned
  person (ADR-0092).
- The event and the task record me as submitter, the assigned person, and the
  reason. I never act with the person’s credentials, and I cannot sign in as
  them.
- The person is not notified yet (planned).

**US-RUN-16. Seeing who holds each open task.** As an administrator or auditor,
I see every open task in a run with the person it is assigned to, so I can
follow the run and act on a step that waits on someone who is away.

- Only administrators and auditors can list a run’s open tasks. Everyone else
  gets the same not-found response as for a hidden run.
- Each task shows its step, its status and the assigned person.
- Only administrators see whom a form may name. Auditors do not.

**US-RUN-17. Cancelling a running run.** As an administrator, I stop a run that
should not continue, giving a reason, so nobody keeps working on it.

- Only administrators may cancel. Anyone else gets 403, and an unknown run gets
  404 (ADR-0087).
- The reason is required: 1 to 1024 characters, not blank, with no NUL
  character. Otherwise the request is refused with 422.
- `RunCancelled` records me as the actor and the reason. The run status becomes
  `cancelled`.
- Its waiting tasks are no longer waiting. Their assignees see no such task, and
  a submission to one returns 409 `run_not_running`.
- A run that is not running cannot be cancelled: 409 `run_not_running`.
- A retry with the same `Idempotency-Key` returns the first response.

**US-RUN-18. Archiving a run.** As an administrator, I archive a completed or
cancelled run, so it leaves the default list while its history stays.

- Only administrators may archive. Anyone else gets 403, and an unknown run gets
  404 (ADR-0087).
- A running run is refused with 409 `run_not_cancelled`. An archived run is
  refused with 409 `run_already_archived`.
- An archived completed run keeps its results and deliverables, and cannot go
  back to an earlier step.
- `RunArchived` records me as the actor. The run status becomes `archived`, and
  every event stays.
- The default run list leaves out archived runs. `?archived=true` lists only
  them, and the usual visibility rules still apply.
- Archived runs are not deleted. Events are append-only (ADR-0013).

**US-RUN-19. Naming people for a run.** As a starter, I name people from a
declared pool in a form, so the run has the people I chose.

- Only active members of the pool can be named. Anyone else is refused with a
  field code, and the run does not change.
- Each named person becomes an appointee (ADR-0092, ADR-0109). They see the run
  and get its notices, as everyone else on the run does.

**US-RUN-20. Choosing a later actor.** As the starter, I choose one of the
people I named as the actor of a later step, so the right person does the work.

- The chosen person must be in the named list, or the submission is refused.
- The later step's task goes to the chosen person, and the activation records
  the field it came from.

**US-RUN-22. Picking people at the start.** As a starter, I pick people from a
declared group in the start form, so the first task goes straight to the right
person.

- A process I can start names the people I can pick. People who may not start
  the process do not see them.
- Only active members of the group can be picked. Anyone else is refused with a
  field code, and no run is created.
- A step can take its actor from the start form, including the first step.
- Each person picked becomes an appointee and sees the run (ADR-0110).

**US-RUN-23. Reading what the starter wrote.** As an actor, I read the start
values that the designer shared with my step, so I know what to do.

- I see only the fields that my step declares, and only while my task waits.
- Each field shows the title that the form gives it (ADR-0101).
- Nobody else gains access to the values (ADR-0111).
- The starter reads the start values they wrote (ADR-0066, ADR-0111).

**US-RUN-24. Opening a run before its steps finish.** As someone who can see a
run, I open its reference data without an error, even while no step has
finished, so the run page loads for the starter at once.

- I get the records I am owed. When I am owed none, the reference data is empty,
  and that is not an error.
- Someone who cannot see the run gets 404 (ADR-0074).
- A person declared for a step ahead (ADR-0106) and a past actor can see the
  run.

**US-RUN-25. Linking an external document.** As an actor, I submit a link to a
document in another system, and later readers can open it, so the document stays
where it is.

- Only an `https` link with a host and without credentials is accepted.
  Otherwise the answer names the field.
- Readers of the value learn which fields are links. A value that was stored
  before the check and does not pass it is not reported as one.
- The engine never opens the link (ADR-0082).

**US-RUN-28. Defaults in a form.** As an actor or starter, I need not type a
default, whichever client I use.

- A field left out of a submission or a start stores its default.
- A field that I clear stays unanswered, unless it is read-only.
- A read-only field with any other value is refused, and the answer names the
  field. Nothing is stored (ADR-0126).

**US-RUN-26. Following a run.** As someone who can see a run, I see its
finished, open and coming steps in order, so I know how far it is.

- Each step that has opened shows when, and who has done it or still has to.
- If an administrator recorded a submission for someone, that is visible.
- Steps that have not opened show their names. A run that has ended has none.
- A step that was open when the run was cancelled is shown as stopped.
- I see no submitted values. For a vote I see who has voted, but how only if I
  am the starter, an auditor or an administrator, or act on a block (ADR-0127).
- Steps that depend on how an earlier one ends are marked.
- Nobody gains access to a run this way.

**US-RUN-21. Naming a run.** As a starter, I give a run a name when I start it,
and I change the name later, so I can tell it apart from other runs of the same
process.

- The name is optional at start. A run without one shows its process name and
  start time.
- Only the starter can rename a run. Anyone else who can see the run is refused.
- A name has 1 to 120 characters and must not be blank.
- Each rename is recorded as `RunRenamed`, with the starter as actor (ADR-0102).

**US-RUN-08. Reverting or reopening.** As someone on an open step, as whoever
finished a step, or as the starter, I send the run back to a finished step with
a reason, so a mistake is corrected where it was made. I can reopen a completed
run the same way.

- From an open step I can go back to any finished step that leads to it. After a
  join I choose the branch, and the other branch keeps its result.
- A step that I finished I can take back until a step directly after it is
  finished. As the starter I can go back to any finished step.
- I learn beforehand which steps would be undone.
- That step and all that follow from it are set aside. Nothing is deleted.
- The step opens again for its actors of today. If there are none, I am told.
- Only the people concerned read the reason. Everyone on the run sees that it
  went back, when and by whom (ADR-0124).
- Planned: a revert that would pass a `pw:reversible="false"` service task is
  refused for everyone, and the refusal names the task (ADR-0039).

**US-RUN-27. Undoing a revert.** As the person who sent a run back, I undo that
until someone has worked on it. As an administrator, I undo it later too, so a
mistaken revert costs nobody their work.

- Everything that was set aside counts again, and the same tasks wait again.
- Work done since is set aside. I learn which steps that affects, and must give
  a reason.
- Only the latest revert can be undone, then the one before it.
- If other branches moved on meanwhile, the run continues from there.
- It is refused if a task would return to someone whose account is not active.

**US-RUN-09. Resubmitting after a revert.** As an actor of a reopened step, I
see my previous submission prefilled and can change it, so I do not start from
scratch.

- The prefill is my latest submission from the previous activation of this step.
- If the data cannot be read, the form starts empty and I can still do the task.
- Planned, with redaction: the page says that my data has been redacted.
- My new submission replaces the earlier one in the current view. The earlier
  submission stays in the log.

**US-SVC-01. A flaky service.** As a starter, my process keeps going when an
external service fails briefly, without anyone noticing.

- A retryable error records `ServiceAttempted` and schedules `RetryScheduled`.
- A later success records `ServiceCompleted`, and the process continues.
- Every attempt sends the same idempotency key.

**US-SVC-02. A terminal service error.** As a designer, a bad input does not
waste retries.

- A terminal error goes straight to exhaustion, with no retries.

**US-SVC-03. Parked runs recover.** As a starter, when my run parks, I am told
why, and it resumes by itself once the cause clears.

- `RunParked` records the reason, and the starter is notified.
- While parked, the engine retries every `park_interval`, indefinitely.
- When the cause clears, `RunResumed` is recorded and the starter is notified.

**US-SVC-04. Reassigning work.** As an administrator, I change the actors on an
active task, so work moves when someone leaves.

- The new actor can open and submit the task.
- The previous actor can no longer submit it.
- `TaskReassigned` records who made the change, the actors removed and the
  actors added.

**US-SVC-05. Inspecting the queue.** As an administrator, I see which jobs are
waiting, how old they are and what they failed with, so I can tell whether
something needs attention.

- `queue list` shows age, run, step, attempt count, next attempt and last error
  class.
- `queue check` lists active runs with no pending job. It reports them and
  changes nothing.
- Filtering by state and age works.

**US-SVC-06. Pruning finished work.** As an administrator, I remove old finished
jobs without losing audit history.

- `queue prune` is a dry run unless `--yes` is given.
- Pruning deletes only finished jobs. Events are untouched.
- A job for a parked or unfinished run is never pruned.

**US-SVC-07. Resolving an unknown outcome.** As an actor named on a service
step, I decide what happened when a call's result was lost, so the process can
continue without the engine repeating an external effect on trust.

- The run parks with reason `OutcomeUnknown`, and a reconciliation task appears
  for me.
- I either supply the result, which completes the step, or confirm the call
  failed, which starts a new attempt with a new key.
- My decision is recorded with my identity.
- The engine does not re-call the tool on its own for an unknown outcome.

## Notifications

**US-NTF-01. Email.** As an actor, I receive an email with the link to my task
when it is assigned to me.

- The email contains the step name and the task id.
- A delivered email records `NotificationSent`.

**US-NTF-02. Webhooks.** As an integrator, I receive signed webhooks for the
events a process declares, so I can react without polling.

- A process declares named webhooks and their event types (US-DES-07).
- My deployment has a webhook of that name, with my URL and its secrets
  (US-NTF-07).
- Each delivery is a CloudEvents envelope, signed under the Standard Webhooks
  specification. I can verify the signature and reject old timestamps.
- A webhook can also send a bearer token, headers and query parameters, for a
  receiver that cannot verify signatures.
- Each event carries an id and its `seq`, so repeats can be ignored. A retried
  event may arrive after later ones, so I sort a run's events by `seq`.
- Note, 2026-12-22: arrival order is no longer promised. Delivery order is per
  `seq`, and receivers must sort (ADR-0094).
- A declared webhook that does not exist records `unbound` for each event
  (US-NTF-05).

**US-NTF-03. Preventing internal requests.** As an operator, the engine refuses
to send webhooks to private or loopback addresses, so a designer cannot aim a
webhook at the internal network.

- A webhook URL that resolves to a private or link-local address is refused.
- A webhook URL that resolves to a loopback address is refused, unless the
  development flag `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is on (ADR-0095).
- The check applies after DNS resolution.

**US-NTF-04. Notification bodies.** As an auditor, I see that a notification was
sent, without its content in the event log.

- `NotificationSent` records the channel and a delivery id only.

**US-NTF-05. Unbound webhooks.** As a deployer, I can see which declared
webhooks do not exist, so a missing endpoint is not discovered only when a
receiver complains.

- `GET /webhook-declarations` lists each declared name with its status.
- The answer to a deployment names the webhooks that the definition cannot use.
- Each matching event for an unbound name records a notification with reason
  `unbound`.

**US-NTF-06. Pruning notifications.** As an administrator, I remove old
notification records when I no longer need them, without touching run history.

- `notifications prune` is a dry run unless confirmed, and shows how many rows
  it would delete.
- Pending notifications are never pruned.
- The run's events are untouched.
- The prune is recorded in the system log with the count and the age.

**US-NTF-07. Managing webhooks.** As a designer or administrator, I manage the
webhooks of the deployment in one place, so several processes can use the same
receiver (ADR-0112).

- I give a webhook a name, a URL and a description. I can add a bearer token,
  headers and query parameters.
- I can restrict a webhook to one definition.
- I see which definitions use a webhook before I change or delete it.
- Secrets are never shown again. They are not sent to a new host unless I enter
  them again.
- Each change is recorded in the system log with my name, without secrets.

## Audit and replay

**US-AUD-01. Reading the history.** As an auditor, I see every event of a run in
order, with who did what and when.

- Events are returned in sequence order.
- Each event shows its actor, time and definition version.

**US-AUD-02. Replaying a run.** As an auditor, I replay a run from its events
and get the same state as the live run.

- Replay uses the pinned definition version.
- Replay does not read the wall clock or call services.
- Recorded completion thresholds, voting quorums and service results are used as
  recorded. A re-evaluation mismatch is reported.

**US-AUD-03. Protecting sensitive data.** As an auditor without access to form
values, I see that a field was submitted and its hash, but not its value.

- Event payloads show field names and hashes.
- Values are readable only from the data table.
- A missing data record shows as redacted. The event log stays complete and
  readable.

**US-AUD-04. Tamper evidence.** As an auditor, I can confirm no event was
altered.

- The application role cannot update or delete events.
- Hash-chain verification is deferred and out of scope for this version.

**US-AUD-05. Auditing privileged actions.** As an auditor, I see every
privileged action that does not belong to a single process, such as deployments,
bootstrapping, membership changes, session revocations and queue pruning, so no
change happens unrecorded.

- Each action appears in the system log with who did it, when, and the reason
  where one is given (ADR-0043).
- The log contains no form data.
- Reading it requires the `Administrators` group.

## Operations

**US-OPS-01. CLI covers the API.** As an operator, I run maintenance commands
from the CLI, which calls the API, so the two cannot drift apart.

- Every API route has a CLI command or a recorded exemption.
- A test fails when a route has neither.
- I can connect the CLI to the development server over HTTP at `localhost`. The
  CLI requires HTTPS for other hosts.
- A failed command tells me the cause in one sentence, and shows the failure
  behind it unless I pass `--quiet`; `--verbose` also shows each request the CLI
  makes. Neither the message nor the log shows my token or a rejected secret.

**US-OPS-03. Deleting an unused group.** As an administrator, I delete a group
that nothing uses, so the list of groups stays current.

- The group and its memberships from every source are removed, and a
  `GroupDeleted` event is recorded.
- Refused with 409 for `Administrators`, and for a group that a deployed
  definition names. Deployed definitions are immutable, so their references stay
  valid.
- Users are not deleted. Deactivation (US-AUTH-06) keeps their history.

**US-OPS-04. Archiving a process.** As an administrator, I archive a process
that is no longer used, so it leaves the list and nobody starts it by mistake.

- Every version leaves the list of definitions, and `archived=true` lists only
  archived processes.
- Starting a run is refused with 409 `process_archived`. Runs in progress
  continue, and nothing is deleted (ADR-0128).
- Only administrators may archive. Anyone else gets 403, and an unknown name
  gets 404.
- Deploying the process again restores it, with the same version if the content
  is the same.
- `ProcessArchived` and `ProcessRestored` are recorded with the actor.

**US-OPS-02. Bootstrapping the first administrator.** As an operator, I create
the first administrator directly on the server, so someone can log in.

- `pwk admin bootstrap` refuses to run when an administrator exists.
- It refuses a password shorter than the configured minimum.
- It is the only command that does not go through the API.

## Discovery and authoring

**US-DIS-01. Finding runs.** As an actor, administrator or auditor, I find runs
by definition, status, starter or current actor, so I can locate work and
records without knowing an id.

- Filters cover definition, status (running, parked, completed), starter and
  current actor.
- Results are sorted by last activity and paged.
- Actors see runs they started or are or were an actor on. A person named in a
  run's form sees it too (ADR-0092). A person declared for a step that is still
  ahead, or a member of a group declared for one, sees the running run until
  that step opens (ADR-0106). Auditors and administrators see all runs.
- A run id returns that run only if the caller can see it. Otherwise the
  response is 404, the same as for an unknown id (ADR-0074).

**US-DIS-02. Previewing a definition.** As a designer, I see a deployed
definition as a diagram, with each step's actor, form, retry and escalation
summary, so I can check it before any run starts.

- The preview shows the supported subset only. An unsupported element is shown
  as an error, matching deploy rejection.
- Given a run, the preview highlights the steps that are active, waiting, parked
  or completed for that run.

**US-DIS-03. Authoring a definition in the browser.** As a designer or
administrator, I draw a process in a modeler in the app, see validation errors
as I work, and deploy it, so I never hand-edit XML.

- The modeler accepts only the supported subset and shows an unsupported element
  as an error on the diagram.
- Deploy runs the same validator as the modeler, so a definition that deploys
  from the modeler also deploys from the CLI.
- Unrouted outcomes (ADR-0029) are shown as errors on the diagram.

**US-DIS-04. My tasks.** As an actor, I see every task waiting on me in one
list, filtered by run, definition, step, deadline or status, so I know what to
do next and in what order.

- The list shows only tasks where I am the actor and the task is waiting. Tasks
  I have already completed are not in it, unless I ask for them.
- Each item shows the run, the step name, the deadline, and how overdue it is.
- Filters: run, definition, step, status, and deadline before or after a given
  time.
- Results are sorted by deadline, soonest first, with no deadline last.
- Each item identifies a task I can open.

**US-DIS-05. Live changes.** As someone who takes part in a run, I learn within
moments when it changes, so my screen stays current without reloading.

- One connection carries changes to every run I started or am or was an actor
  on, or was named on (ADR-0092). As an auditor or administrator, it carries
  changes to every run (ADR-0091).
- A change notice holds only the run and its new revision. I read the run again
  to see what changed.
- A change that is rolled back sends nothing.
- When I become an actor on a run, or am declared for a step still ahead, I get
  notices from its next change (ADR-0106).
- If the server loses track of changes, it closes my connection. After I
  reconnect, I read everything again.

**US-DIS-06. Runs waiting on my team.** As a team member, auditor or
administrator, I can list the runs that wait on a team, so I see where the team
is needed.

- The list keeps only runs I can see (ADR-0075). Being a team member shows me a
  run while a step bound to a team I belong to is still ahead (ADR-0106). Once
  that step opens, I see the run only through a task I hold.
- A run waits on a team when an open step is bound to that group. Only the
  binding counts, not the current members.
- An unknown team name gives an empty list.

**US-DIS-07. Downloading a deployed definition.** As a designer or
administrator, I download the bundle of a deployed version, so I can check what
runs. Every signed-in user reads its BPMN, so the run and task pages can draw
the process.

- The BPMN is served as XML and never as HTML. Every signed-in user may read it
  (ADR-0137).
- The bundle is a ZIP of every stored file, including templates and assets.
- Other people do not get the bundle. They see the definition list, summary and
  BPMN only.
