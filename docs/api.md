# API reference

Routes and commands are available unless the row or section says **Planned**.
Check `GET /openapi.json` on your server for the routes and models it exposes.
Prefix API paths with `/api/v1` and CLI commands with `prozesswerk`. The probes
and OpenAPI document are at the server root. See ADR-0045 for API conventions
and ADR-0012 for CLI coverage.

## Conventions in brief

- Authentication: a bearer token, or the `HttpOnly` cookie for browsers
  (ADR-0019).
- All clients must send `X-Prozesswerk-Request: 1` on POST, PUT, PATCH and
  DELETE.
- Outside `/auth`, POST requests that change data require `Idempotency-Key`,
  except `POST /definitions/archive`, which can be repeated safely. Use a UUID
  unless noted otherwise. Receipts expire after the configured retention period.
- API errors use `application/problem+json` (RFC 9457). Branch on `type`. See
  [Problem types](#problem-types).
- Lists take `limit` (1–200, default 50) and `cursor`, and return `items` and
  `next_cursor`. Run events use `after_seq` and `next_seq` instead. The lists
  page by keyset. The cursor is an opaque string that names the last row seen:
  send it back unchanged. A cursor that does not parse returns 422. Open tasks
  sort by deadline, soonest first, with no deadline last (ADR-0097, ADR-0098).
  Users sort by display name, groups by name and runs by latest activity
  (ADR-0100).

## Authentication (`auth`)

Local accounts support `local/login`, `refresh`, `me` and `logout` with cookies
or bearer tokens. Use JSON and send `X-Prozesswerk-Request: 1` on every POST.
Authentication bodies have a 64 KiB limit. Login, refresh and logout do not take
an `Idempotency-Key`.

Open `GET /auth/login` to sign in with OIDC. Use `?all=1` to choose between
enabled methods. With only local login, both show the local form. `return_to`
defaults to `/`. Use a path on the engine origin or an absolute URL on an
explicitly allowed browser origin: HTTPS, or HTTP on `localhost` (ADR-0064,
ADR-0089). The callback sets host-only cookies and redirects to that target.
Start again if the login attempt expires.

To get the person back when single sign-on fails, send `failure_to` as well,
under the same rules. The engine then redirects there with `login_error` in the
query: `cancelled`, `refused`, `unavailable` or `expired` (ADR-0122). Without
it, a failure is a problem response in the browser window.

`callback` is the absolute URL of the engine's `/api/v1/auth/callback` as the
browser sees it, for example `https://example.org/api/v1/auth/callback`, or
`http://localhost:5174/api/v1/auth/callback` through a development proxy. It is
required to start an OIDC login. The same HTTPS and localhost rules apply, and
the provider must have registered the URL (ADR-0104).

For a sibling UI, send requests to the engine with `credentials: "include"`.
Keep the request headers below. Coordinate refresh across tabs. Two attempts
with the same refresh token revoke the session.

`POST /auth/cli/device` takes no body. It returns `verification_uri`, the
code-prefilled `verification_uri_complete` when the provider offers it,
`user_code`, `expires_in`, `interval` and a private `ticket`. Times are in
seconds. Open the complete URI when present, otherwise show the URI and user
code. Keep the ticket in memory. Wait for `interval` before sending
`{"ticket": "…"}` to `POST /auth/cli/token`. On 202, wait for the new `interval`
before polling again. On 200, use the engine token pair. Stop on expiry or an
error. Neither request uses an idempotency key. A disabled provider returns 404.
A provider without a device endpoint returns 501. The loopback fallback is not
implemented yet.

Browser clients send `X-Prozesswerk-Session: cookie` on login and refresh. Send
`username` and `password` on login. Send no body on refresh. Both return 204 and
set two secure cookies. Logout clears both. Never mix a bearer header with
browser credentials. The header takes precedence, even if it is invalid.

By default, login takes `username` and `password`. Refresh takes
`refresh_token`. Each returns `access_token` and `refresh_token` with
`Cache-Control: no-store`. Replace the previous refresh token immediately. Do
not retry a spent token. Use `Authorization: Bearer <access_token>` for `me` and
`logout`. The `me` response contains `id`, `display_name`, `email`, `groups`,
`is_admin` and `locale`. Logout returns 204. Invalid credentials return 401 and
limited attempts return 429.

An interface can keep its own settings for the caller under
`/auth/me/preferences/{client}`, for example `werkbank`. The name has 1 to 63
lower-case letters, digits or hyphens and starts with a letter. Send only the
keys that change. The engine does not check what the values mean, so check them
when you read them. Any client signed in as the person can read them. Do not
store secrets.

| Method and path                       | Purpose                                                                                                                                             | CLI                                         |
| ------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| `GET /auth/login`                     | Seamless login redirect. `?all=1` shows the chooser (ADR-0005).                                                                                     | Exempt: browser                             |
| `GET /auth/callback`                  | OIDC callback. Checks `state` and `nonce`.                                                                                                          | Exempt: browser                             |
| `POST /auth/local/login`              | Local password login. 404 when local auth is disabled.                                                                                              | `auth login --local USERNAME`               |
| `POST /auth/refresh`                  | Rotates the refresh token and returns a new access token (ADR-0006).                                                                                | Automatic before authenticated CLI requests |
| `POST /auth/logout`                   | Revokes the current session.                                                                                                                        | `auth logout`                               |
| `GET /auth/methods`                   | Enabled sign-in methods and `password_min_length`, e.g. `{"oidc": bool, "local": bool, "password_min_length": int}`. No token (ADR-0076, ADR-0090). | Exempt: read before login                   |
| `GET /auth/me`                        | The current user, groups, rights and whether the account has a local password (`has_local_password`).                                               | `auth whoami`                               |
| `PUT /auth/me/locale`                 | Sets the caller’s language from `{"locale": "de-CH"}`, or clears it with null. Returns 204. No `Idempotency-Key` (ADR-0118).                        | `auth set-locale [LOCALE]`                  |
| `GET /auth/me/preferences/{client}`   | What one interface stored for the caller, or `{}` (ADR-0119).                                                                                       | `auth show-preferences INTERFACE`           |
| `PATCH /auth/me/preferences/{client}` | Merges top-level keys and returns the result. Null removes a key. No `Idempotency-Key` (ADR-0119).                                                  | `auth set-preferences INTERFACE CHANGES`    |
| `POST /auth/cli/device`               | Starts the device flow (ADR-0011).                                                                                                                  | `auth login`                                |
| `POST /auth/cli/token`                | Polls the device flow until approved.                                                                                                               | `auth login`                                |
| `POST /auth/cli/loopback`             | **Planned:** exchanges a one-time loopback code.                                                                                                    | `auth login --loopback`                     |

## Definitions (`processes`)

You can deploy, list and inspect checklist definitions. Send the ZIP as the
request body with `Content-Type: application/zip`, a UUID in `Idempotency-Key`
and `X-Prozesswerk-Request: 1`. The archive and its expanded contents must each
fit in 5 MiB. Alternatively, send a plain `process.bpmn` file with
`Content-Type: application/bpmn+xml` (`application/xml` and `text/xml` also
work). The engine deploys it as a bundle that holds only that file (ADR-0088),
and it has the same hash as a ZIP with the same file. The BPMN declares the
start rule. For example, `pwk definitions deploy draft.zip` reads the rule from
`process.bpmn`. `pwk definitions deploy draft.bpmn` sends a plain BPMN file in
the same way.

Deploy and show return `id`, `name`, `version`, `bundle_hash`, `start_kind`,
`start_ref` (the participant name or null for `any_authenticated`),
`participants` (participant names mapped to kinds), `start_form` (the start form
schema, or null), `icon` (the Lucide name from the process, or null; ADR-0121)
and `time_zone` (ADR-0130). `candidates` lists the active members that each
people field of the start form offers. It is filled with `startable=true`, and
when you show one version that you may start. Otherwise it is empty (ADR-0110).
List returns these records in `items` with `next_cursor`. Repacking the files of
the latest version returns that version. Deploying the files of an older version
creates a new version, which restores them (ADR-0014). Reusing an unexpired key
for different files returns 409. The server checks membership of `Designers` or
`Administrators` on every upload.

An administrator archives a process in all its versions with
`POST /definitions/archive` and the body `{"name": "Team sign-off"}`. The answer
is 204, also if the process is archived already. Archived processes are not
listed and cannot be started, but each version can still be read by its ID, and
runs in progress continue. `GET /definitions?archived=true` lists only them.
Deploying the process again restores it (ADR-0128).

For date fields, `start_form` and task `form` return a suggested date as a JSON
Schema `default` in `YYYY-MM-DD` form (ADR-0113). A definition GET uses the
request date. The deployment response uses the version’s deployment date. Tasks
use the stored suggestions for that activation. The XML and bundle keep the
original rules.

`time_zone` on definitions and tasks is the process’s IANA time zone, or null.
Show it next to each time in a form. Every `time-local` and `date-time-local`
value is in that zone (ADR-0130). If a `date-time-local` field suggests both
parts, they arrive as one `default`. If it suggests only one, the form keeps
`x-pw-default-date` as a `YYYY-MM-DD` date or `x-pw-default-time` as `HH:MM`.
Prefill that part only.

A submission or kickoff that leaves out a field with a `default` stores that
default. Send null for a field that the person cleared. It then stays
unanswered. A read-only field accepts only its default. Another value returns
422 with field code `read_only` (ADR-0126).

Deploy and validate accept an optional `base` query parameter (ADR-0108):

- `base=<definition id>`: the version you edited. Send plain BPMN; the engine
  takes the other files from that version. A ZIP returns 415. If a newer version
  exists, the problem is `base_superseded`. If you renamed the process, it is
  `process_renamed`.
- `base=none`: you want a new process. If the name is taken, the problem is
  `process_exists`.

The CLI sends no `base`. For an invalid bundle, the 422 problem includes `type`
and `path` (null if there is no file). BPMN errors include `element`,
`element_id`, `line` and `column`. `element_id` is the ID of the element, or of
the nearest element around it that has one. It is null if there is none.
Locations start at 1. If a person or group cannot be resolved, `participant`
names its declaration. The engine reports the first error only.
`definitions deploy` and `definitions validate` write these diagnostic fields as
JSON to standard error and exit with status 1.

| Method and path                 | Purpose                                                                                                                                                                                                                                                                                       | Who                           | CLI                      |
| ------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------- | ------------------------ |
| `POST /definitions`             | Deploys a checklist ZIP with BPMN, templates and assets (ADR-0048), or a plain BPMN file (ADR-0088). The BPMN includes the start rule (ADR-0035).                                                                                                                                             | `Designers`, `Administrators` | `definitions deploy`     |
| `GET /definitions`              | Lists versions by deployment time, newest first. With `startable=true`, lists only the latest version of each name that the caller may start (ADR-0079), with `candidates` for its start form (ADR-0110). Archived processes are left out, unless `archived=true` lists only them (ADR-0128). | Any authenticated user        | `definitions list`       |
| `GET /definitions/{id}`         | One definition, with its start rule and declared participants, and `candidates` if the caller may start it (ADR-0110).                                                                                                                                                                        | Any authenticated user        | `definitions show`       |
| `GET /definitions/{id}/summary` | **Planned:** each step with its actor source, form, retry and escalation summary, and any unsupported element (US-DIS-02).                                                                                                                                                                    | Any authenticated user        | `definitions summary`    |
| `GET /definitions/{id}/xml`     | The deployed `process.bpmn` as XML, so every reader can draw the process (ADR-0084, ADR-0137).                                                                                                                                                                                                | Any authenticated user        | `definitions show --xml` |
| `GET /definitions/{id}/bundle`  | The deployed bundle as a ZIP, with every stored file (ADR-0084). Browser download; no CLI command yet.                                                                                                                                                                                        | `Designers`, `Administrators` | —                        |
| `GET /directory`                | Lists active logins (`provider`, `subject`, `display_name`) and every group with the logins of its members, for choosing participants (ADR-0114). `include_inactive=true` adds deactivated accounts. No sign-in data.                                                                         | `Designers`, `Administrators` | `directory list`         |
| `POST /definitions/archive`     | Archives a process in all its versions, so that it is not listed and cannot be started (ADR-0128).                                                                                                                                                                                            | `Administrators`              | `definitions archive`    |
| `POST /definitions/validate`    | Validates a bundle or a plain BPMN file as a deployment does, and stores nothing. Used by the modeler (ADR-0033).                                                                                                                                                                             | `Designers`, `Administrators` | `definitions validate`   |

## Guest tasks (planned)

A guest can read and submit only the task named by the invitation (ADR-0065).
Use the ordinary task form and submission format. Other task IDs return 404. The
guest cannot list runs or tasks, browse history or use account endpoints. The
invitation exchange and session transport are not available yet.

## Running a checklist today

After login, follow these steps:

1. `GET /definitions?startable=true` lists the latest versions you may start.
   `POST /runs` takes `{"definition_id":"<uuid>"}` and optional `kickoff`
   values. Choose the latest version. The caller must satisfy the start rule
   (`any_authenticated`, `person`, `group` or `people`). A superseded version
   returns 409. An existing run keeps its original version.
2. `GET /runs` lists runs visible to you. `GET /runs/{id}` returns the current
   `status`, `head_seq` and `active_steps`. Each active step has its `id`, its
   `name`, `deadline_at` and `waiting_on`, the people whose tasks are still
   waiting (ADR-0071). Poll it to track progress.
3. `GET /tasks` lists your waiting assignments, soonest deadline first
   (ADR-0098). Add `run=<uuid>` to list only those in one run. An unknown run,
   or one you cannot see, gives an empty list. `GET /tasks/{id}` returns
   `step_id`, `deadline_at` (null without a due date), `form` (null if absent)
   and `head_seq`. Use that revision when submitting work. Both responses
   include `step_name`, `action_label` and `done_label` from the pinned
   definition. Missing labels are null. `inputs` lists the earlier fields the
   task may read, such as `[{"step":"draft","field":"summary"}]`. It names the
   fields only. Read their values from the run's deliverables.
4. `POST /tasks/{id}/submissions` takes `{"head_seq":3}` for a task without a
   form or, for example, `{"head_seq":3,"data":{"summary":"Draft ready"}}`. The
   response is the updated run. A 422 response can identify invalid fields in
   `fields`. On 409, `type` names the cause (see
   [Problem types](#problem-types)).
5. The starter, auditors and administrators can use `GET /runs/{id}/events`.
   Pass `next_seq` as `after_seq` for the next page. A null `next_seq` ends the
   page sequence. Each event includes `definition_id` and `definition_version`
   (US-AUD-01). Events contain references, not submitted values.

For both POST requests send `X-Prozesswerk-Request: 1` and a unique UUID in
`Idempotency-Key`. Retry an interrupted request with its original key and body.
The server returns the original run view while the key is valid. Changing the
request under that key returns 409.

The checklist path uses one submission per step, including steps assigned to a
group. It does not yet support worklist filters, prefill, notifications.

`/api/v1/updates` is a WebSocket for change notices (ADR-0072). It sends
`{"run_id": "<uuid>", "head_seq": 7}` when a run you started, or are or were an
actor on, records an event. Auditors and administrators get it for every run
(ADR-0091). Read the run again over HTTP when `head_seq` is newer than yours.
The server accepts the socket only when it is listening, so read everything
again after each connect. Close code `1012` means the server lost track of
changes; reconnect. Code `4401` means the access token expired; refresh it and
reconnect. `pwk runs watch` prints each notice as a JSON line and handles both
codes itself.

Use `GET /runs/{id}/deliverables` or `pwk runs deliverables RUN_ID` to read your
own submissions, the inputs to your waiting tasks and completed outputs shared
with you (ADR-0066). If you started the run, the start form values you wrote
appear under the start event's ID, as do start values shared with your step
(ADR-0111). The response groups fields by step, for example
`{"steps":{"joe_task":{"result":"Draft"}},"names":{"joe_task":"Joe's task"},"labels":{"joe_task":{"result":"Your result"}},"links":{"joe_task":[]},"head_seq":5}`.
The keys of `steps` are the step IDs from the definition, which are unique
within it. `names` gives the label of each of those steps, or null if the
definition sets none (ADR-0101). `labels` gives the `title` that the form sets
for each field returned. A field without a title is left out. `links` names the
fields that hold a checked `https` link (ADR-0082). Show other values as text.
`head_seq` is the run revision the fields were read at. Compare it with the run
on screen. An empty `steps` object means you have access but there are no
records to read. A null step means the referenced record is missing. A run you
cannot see, and an unknown run, both give 404 (ADR-0074). A run you can see but
have no grant for gives 200 with an empty `steps` object. Expect 503 if a
required reader is unavailable. Do not cache these responses.

Auditors and administrators can call `GET /runs/{id}/replay` or use
`runs replay RUN_ID`. The response contains `run_id`, `head_seq` (the number of
recorded events) and `mismatches`. An empty list means the checklist projections
match. `run`, `activations` and `tasks` name the projections that differ.
`completion` indicates a recorded threshold that differs from the definition.
`events` means the engine could not reconstruct a consistent history. Replay
neither repairs rows nor reads submitted values.

## Runs (`processes`)

| Method and path               | Purpose                                                                                                                                                                                                                                                                                                                                                                                              | Who                                                                                                                         | CLI                                      |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| `POST /runs`                  | Starts a run of a definition. Optional `kickoff` values are checked against its start form (ADR-0079).                                                                                                                                                                                                                                                                                               | Start rule of the definition                                                                                                | `runs start`                             |
| `GET /runs`                   | Lists runs by latest activity, newest first. `?team=` keeps runs with an open step bound to that group (US-DIS-06). Archived runs are left out, unless `?archived=true` lists only them (ADR-0087). `?status=` keeps runs that are `running`, `completed` or `cancelled`. Repeat it for several (ADR-0087). Takes `limit` and `cursor`, an opaque string from the previous `next_cursor` (ADR-0100). | Starter, past or present actors, and people declared for a step still ahead (ADR-0106); auditors and administrators see all | `runs list --team`, `runs list --status` |
| `/updates` (WebSocket)        | Change notices for runs you take part in (ADR-0072), or for every run if you are an auditor or administrator (ADR-0091).                                                                                                                                                                                                                                                                             | Starter, past or present actors, and people declared for a step still ahead (ADR-0106); auditors and administrators see all | `runs watch`                             |
| `GET /runs/{id}`              | One run, with its projections.                                                                                                                                                                                                                                                                                                                                                                       | As above                                                                                                                    | `runs show`                              |
| `POST /runs/{id}/archive`     | Archives a completed or cancelled run, hiding it from the default list (ADR-0087).                                                                                                                                                                                                                                                                                                                   | `Administrators`                                                                                                            | `runs archive`                           |
| `POST /runs/{id}/name`        | Renames a run, for its starter only (ADR-0102).                                                                                                                                                                                                                                                                                                                                                      |
| `POST /runs/{id}/cancel`      | Stops a running run with a reason and records who did it (ADR-0087).                                                                                                                                                                                                                                                                                                                                 | `Administrators`                                                                                                            | `runs cancel`                            |
| `GET /runs/{id}/events`       | Events in sequence order strictly after `after_seq` (default 0).                                                                                                                                                                                                                                                                                                                                     | Auditors, starter, administrators                                                                                           | `runs events`                            |
| `GET /runs/{id}/tasks`        | Lists one page of the open tasks of a run with their assignees (US-RUN-16). Administrators also get `candidates`, as on `GET /tasks/{id}` (ADR-0092). Sorted by deadline, soonest first (ADR-0098). Takes `limit` and `cursor`, an opaque string from the previous `next_cursor`. Returns `next_cursor`. A cursor that does not parse returns 422 (ADR-0097).                                        | Auditors and administrators                                                                                                 | `runs tasks`                             |
| `GET /runs/{id}/deliverables` | Reads shared submission fields (ADR-0066).                                                                                                                                                                                                                                                                                                                                                           | Readers with a grant                                                                                                        | `runs deliverables`                      |
| `GET /runs/{id}/diagram`      | **Planned:** definition with the run’s state on each step (US-DIS-02).                                                                                                                                                                                                                                                                                                                               | Auditors, starter, administrators                                                                                           | `runs diagram`                           |
| `GET /runs/{id}/activations`  | Every step that has opened, with its status and the people who have done it or still have to, and the `upcoming` steps (US-RUN-26, ADR-0123). `certain` is false for a step that depends on an outcome (ADR-0127). Contains no submitted values.                                                                                                                                                     | As `GET /runs/{id}`                                                                                                         | `runs activations`                       |
| `GET /runs/{id}/replay`       | Rebuilds the run from its events and reports any mismatch with the recorded state (US-AUD-02). Read-only.                                                                                                                                                                                                                                                                                            | Auditors and administrators                                                                                                 | `runs replay`                            |
| `POST /runs/{id}/revert`      | Sends the run back to a finished step, or reopens a completed run. `undoes` in `/activations` lists the steps the caller may choose (ADR-0124).                                                                                                                                                                                                                                                      | Rules in ADR-0124                                                                                                           | `runs revert`                            |
| `POST /runs/{id}/revert/undo` | Undoes the latest revert (ADR-0124).                                                                                                                                                                                                                                                                                                                                                                 | Whoever made it, `Administrators`                                                                                           | `runs undo-revert`                       |

The starter may name a run when starting it, with an optional `name` of 1 to 120
characters that is not blank. `POST /runs/{id}/name` takes the same kind of
`name` and changes it. It needs the same headers and key as other commands, and
works whatever the run's status. Only the starter may rename a run, so anyone
else gets 403, and an unknown run gets 404 (ADR-0102).

An administrator cancels a running run with `POST /runs/{id}/cancel`. Its JSON
body has a `reason` of 1–1024 characters that is not blank, and it needs
`X-Prozesswerk-Request: 1` and an `Idempotency-Key`. The response is the run,
with status `cancelled`. A cancelled run accepts no submissions, and its waiting
tasks are no longer listed. A run that is not running returns 409
`run_not_running` (ADR-0087).

An administrator archives a completed or cancelled run with
`POST /runs/{id}/archive`, using the same headers and key and no body. The
response is the run, with status `archived`. A running run returns 409
`run_not_cancelled`, and an archived run returns 409 `run_already_archived`.
`GET /runs` leaves out archived runs, and `?archived=true` lists only them.
Archiving deletes nothing, and a completed run keeps its results and
deliverables. It cannot go back to an earlier step any more (ADR-0087).

A run or task you cannot see returns `404`, the same as one that does not exist
(ADR-0074). Failing the start rule still returns `403`, because the definition
is already known to the caller.

**Planned:** `GET /runs` filters by definition, starter and current actor, and
by the status `parked` (US-DIS-01).

`POST /runs/{id}/revert` takes
`{"target_step": "review", "reason": "...", "head_seq": 12}`. The reason has 1
to 1024 characters. The response is the run. Read `GET /runs/{id}/activations`
first: `undoes` in an item is set if the caller may choose that step, and lists
the other steps that this would undo. `reverts` lists each revert, with its
reason only for the people concerned. `can_undo` tells whether the caller may
undo it, and `discards` names the steps whose newer work that would set aside.

`POST /runs/{id}/revert/undo` takes `head_seq` and an optional `reason`, which
is required if work would be set aside (422 with `fields`).

A task that a revert opened again has `returned`, with who sent it back, when
and why. `GET /tasks/{id}` also gives `previous`: the caller's own earlier
answers, as a starting point for the form. It is null in lists, and if the
values cannot be read.

## Tasks and submissions (`processes`)

| Method and path                | Purpose                                                                                                                                                                   | Who                        | CLI                 |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- | ------------------- |
| `GET /tasks?run=`              | Lists waiting tasks by deadline, soonest first, optionally in one run. Takes `limit` and `cursor`, an opaque string from the previous `next_cursor` (ADR-0097, ADR-0098). | Assigned actor             | `tasks list`        |
| `GET /tasks/{id}`              | Returns the assignment, form, labels, run revision and `candidates`: the active members of each pool that a people field draws from (ADR-0092).                           | Assigned actor             | `tasks show`        |
| `POST /tasks/{id}/submissions` | Takes `head_seq` and optional `data`. To block the step, takes `"choice": "veto"` and a `reason` instead of `data` (ADR-0127). Returns the updated run.                   | Assigned actor             | `tasks submit`      |
| `GET /activations`             | Lists the open votes that you may close, oldest first, each with a `tally` (ADR-0129). Takes `limit` and `cursor`.                                                        | People named by `pw:close` | `activations list`  |
| `POST /activations/{id}/close` | Closes a vote with the answers it has. Takes `head_seq`. Returns the updated run.                                                                                         | People named by `pw:close` | `activations close` |

For example, use
`pwk tasks submit TASK_ID --head-seq 3 --data '{"summary":"Draft ready"}'`. Use
the revision from `tasks show`. Omit `--data` for a task without a form.

If a task has `can_block`, its actor can block the step with
`pwk tasks submit TASK_ID --head-seq 3 --choice veto --reason "No total"`. A
step without `pw:veto` answers `403`. In the same way, `can_abstain` allows
`--choice note`, with an optional reason. `unapproved` on a task names an
earlier step that was not approved and led to this one, with its outcome and who
blocked or abstained. The outcome `deadline` means that its time ran out.

`next_escalation` on a task and on an open step says what happens at
`deadline_at`: `assign` gives the step to other people, `end` ends it, and null
means nothing. `handed_over` tells the actor that others did not finish the step
in time (ADR-0131). In `GET /runs/{id}/activations`, the opening that they lost
has the status `handed_over`, and a step whose time ran out before it was
finished or approved has `out_of_time`.

### Task extensions (planned)

The planned API extends the same routes. Use `tasks submit` for both ordinary
work and votes. For ordinary work the client can omit `choice`. The engine
records `count` for the submission. A voting step also takes `veto` and `note`
where it allows them.

| Method and path                                                    | Purpose                                                                                                 | Who                                                                                                                | CLI                    |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ | ---------------------- |
| `GET /tasks?run=&definition=&step=&status=&due_before=&due_after=` | My tasks (US-DIS-04). Defaults to `status=waiting`, sorted by deadline.                                 | The caller                                                                                                         | `tasks list`           |
| `GET /tasks/{id}`                                                  | The task: form schema, prefill, deadline, the run `head_seq`.                                           | The actor, or the process owner where proxy is allowed                                                             | `tasks show`           |
| `POST /tasks/{id}/submissions`                                     | Submits work or casts a vote, with data if asked. With `reason`, records a proxy submission (ADR-0083). | The actor; the process owner for a proxy vote where allowed; an administrator for a proxy submission where allowed | `tasks submit`         |
| `POST /activations/{id}/close`                                     | Planned: closes a vote below quorum as approved, `{ "mode": "forced" }`.                                | The owner (ADR-0041)                                                                                               | `activations close`    |
| `POST /activations/{id}/reassignments`                             | Adds and removes actors on an open activation (ADR-0043).                                               | `Administrators`                                                                                                   | `activations reassign` |

`reason` is required for a proxy vote. The response is the task row, with
`status` and the activation's `count_total`.

A proxy submission (ADR-0083, `tasks submit --reason` in the CLI) is refused
with `403` when the caller is not an active administrator, or when the step does
not declare `pw:proxy`. It is refused with `409` `use_own_submission` when the
task is the caller’s own. The current problem types are listed under
[Problem types](#problem-types).

## Service attempts (`processes`, planned)

| Method and path                                  | Purpose                                                                           | Who                      | CLI                |
| ------------------------------------------------ | --------------------------------------------------------------------------------- | ------------------------ | ------------------ |
| `POST /activations/{id}/attempts/{n}/resolution` | Resolves an unknown outcome: supplies the result, or confirms failure (ADR-0042). | The reconciliation actor | `attempts resolve` |

Body: `{ "resolution": "supplied_result", "result": {...} }` or
`{ "resolution": "confirmed_failed" }`.

## Data records (`processes`, planned)

| Method and path                  | Purpose                                                  | Who              | CLI           |
| -------------------------------- | -------------------------------------------------------- | ---------------- | ------------- |
| `POST /data-records/{id}/redact` | Redacts a record (ADR-0024). Recorded as `DataRedacted`. | `Administrators` | `data redact` |

## Notifications and system webhooks (`notifications`, planned)

| Method and path                            | Purpose                                                                                                              | Who                                 | CLI                             |
| ------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- | ----------------------------------- | ------------------------------- |
| `POST /system-webhooks`                    | Creates a system webhook. Body includes `auth_mode`. The secret or token is returned once.                           | `Administrators`                    | `system-webhooks create`        |
| `GET /system-webhooks`                     | Lists the caller's subscriptions.                                                                                    | The owner; `Administrators` see all | `system-webhooks list`          |
| `GET /system-webhooks/{id}`                | One subscription. Never returns the secret.                                                                          | As above                            | `system-webhooks show`          |
| `PATCH /system-webhooks/{id}`              | Changes event types, or disables the subscription.                                                                   | Owner                               | `system-webhooks update`        |
| `GET /system-webhooks/{id}/deliveries`     | Recent notification rows for the subscription.                                                                       | Owner                               | `system-webhooks deliveries`    |
| `POST /system-webhooks/{id}/rotate-secret` | Issues a new secret. The old one stays valid for 24 hours, then expires. Returned once.                              | Owner                               | `system-webhooks rotate-secret` |
| `POST /notifications/prune`                | Deletes notification rows older than an age that are no longer pending. Dry run unless `"confirm": true` (ADR-0050). | `Administrators`                    | `notifications prune`           |
| `GET /notifications`                       | Every notification and its status, for administrators. Filters: channel, status, run.                                | `Administrators`                    | `notifications list`            |

## Webhooks (`notifications`)

A webhook is an endpoint of the deployment. Definitions refer to it by name, and
several can share it (ADR-0112). The routes exist only when the secrets key ring
is configured, with `PROZESSWERK_WEBHOOKS_KEYS` (ADR-0096). An identity provider
is not needed.

| Method and path             | Purpose                                                                                                                | Who                           | CLI                                  |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------- | ----------------------------- | ------------------------------------ |
| `GET /webhooks`             | Lists one page of webhooks by name.                                                                                    | `Designers`, `Administrators` | `webhooks list`                      |
| `GET /webhooks/{name}`      | One webhook.                                                                                                           | `Designers`, `Administrators` | `webhooks show`                      |
| `PUT /webhooks/{name}`      | Replaces every setting. With `?create=true`, creates the webhook and returns its signing `secret` once, with 201.      | `Designers`, `Administrators` | `webhooks create`, `webhooks change` |
| `DELETE /webhooks/{name}`   | Deletes a webhook and its secrets. Matching events then record `unbound`.                                              | `Designers`, `Administrators` | `webhooks delete`                    |
| `GET /webhook-declarations` | Lists the names that the latest version of each definition declares, with `events` and `status`: `bound` or `unbound`. | `Designers`, `Administrators` | `webhooks declared`                  |

A `PUT` body holds every setting. A setting that is left out is cleared:

```json
{
  "url": "https://example.org/hooks/finance",
  "description": "Ledger",
  "process": null,
  "bearer": { "value": "TOKEN" },
  "headers": [{ "name": "x-team", "value": "books" }],
  "query": [{ "name": "code", "value": "CODE", "secret": true }]
}
```

- `url` must be HTTPS, without credentials or a fragment, and its host must
  resolve only to public addresses. Everyone who can list webhooks sees the
  whole URL. Put a token in a secret query parameter, not in `url`.
- `process` restricts the webhook to one definition. `null` lets all of them use
  it. A definition that may not use a webhook is treated as if it did not exist.
- `headers` and `query` take up to 20 entries each. Header names are stored in
  lower case. Headers that the engine sets are refused, for example
  `authorization`, `host`, `content-*` and `webhook-*`.
- Secrets are never returned. A read shows a secret with `"value": null`. Send
  it back like that to keep the stored value. If the host or port of `url`
  changes, this returns 422 `webhook_secret_required`: set the secret again or
  leave it out.
- A read lists the definitions that use the webhook in `used_by`: their latest
  version names it, or a version with a running run does.

Without `create`, a `PUT` for a name that does not exist returns 404. With it, a
name that exists returns 409 `webhook_exists`. Every change is recorded in the
system log, with the host but without secrets or the full URL.

Both lists take `limit` (1–200, default 50) and `cursor`, and return
`next_cursor`. Send the cursor back unchanged.

Each delivery is a CloudEvents envelope with a top-level `seq` (processes.md,
Webhooks). Deliveries are not in sequence order: a retried event can arrive
after later events of its run. Receivers sort by `seq`.

Not built: rotation of the signing secret. Delete the webhook and create it
again to replace it.

## Administration (`admin`)

Active administrators can create and list users and groups and change local
memberships. Use `X-Prozesswerk-Request: 1` for POST, PUT and DELETE. On
creation, send a UUID `Idempotency-Key` and either `username` and `password` for
a user or `name` for a group. A new password must have at least the configured
`password_min_length` characters (12 by default, ADR-0090). Creation
returns 201. Reuse the key only with identical input. A conflict returns 409.
Both lists accept `limit` and `cursor` and return `items` and `next_cursor`. The
cursor is an opaque string from the previous `next_cursor`, sent back unchanged.
A cursor that does not parse returns 422 (ADR-0100).

Use the user UUID and group name to change a local membership. Repeating the
change returns `{"changed":false}`. A missing target returns 404. Removing the
last administrator with an enabled login method returns 409 (ADR-0067).

`POST /users/{user_id}/reactivate` requires `X-Prozesswerk-Request: 1` and an
`Idempotency-Key`. It returns 204 and lets the account sign in again. Sessions
that deactivation ended stay ended, so the person signs in again to get a new
one (ADR-0085). Reactivating an active account returns 204 and records nothing.
A retry with the same key returns the first response. The same key for another
account returns 409 `idempotency_conflict`. A missing account returns 404.

`POST /users/{user_id}/password` requires `X-Prozesswerk-Request: 1` and an
`Idempotency-Key`. The body is `password`, which must have at least the
configured `password_min_length` characters (12 by default, ADR-0090) and at
most 4096, and, when you change your own password, `current_password`. It
returns 204 and ends the account’s other sessions (ADR-0078). A short password
returns 422. A wrong current password returns 403 `current_password_incorrect`.
A missing one returns 403. Limited attempts return 429. Retries follow the rules
in [Password changes](#authentication-auth).

`POST /users/{user_id}/display-name` takes `display_name` and needs
`X-Prozesswerk-Request: 1` and an `Idempotency-Key`. It returns 204. The holder
may rename their own local account, and an administrator may rename any local
account (ADR-0086). The name is trimmed, then must have 1 to 255 characters and
must not contain control or format characters (Unicode categories Cc and Cf).
Otherwise the response is 422. Accounts without a local login return 404. A
retry with the same key returns 204 and does not rename again. The same key with
another name returns 409 `idempotency_conflict`.

| Method and path                                | Purpose                                                                                                                   | Who                        | CLI                      |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | -------------------------- | ------------------------ |
| `GET /users`                                   | Lists accounts, each with its `groups` (`group_id`, `name`, `source`), `is_active` and `local_login`.                     | `Administrators`           | `users list`             |
| `GET /groups`                                  | Lists groups, each with its `members` (`user_id`, `display_name`, `is_active`, `source`).                                 | `Administrators`           | `groups list`            |
| `DELETE /groups/{group}`                       | Deletes a group and its memberships. Refused for `Administrators` and for a group a deployed definition names (ADR-0084). | `Administrators`           | `groups delete`          |
| `POST /groups`                                 | Creates an empty group.                                                                                                   | `Administrators`           | `groups create`          |
| `POST /users`                                  | Creates a local account (ADR-0004).                                                                                       | `Administrators`           | `users create`           |
| `POST /users/{user_id}/password`               | Sets a local password. Holders give `current_password`; see Password changes in [Authentication](#authentication-auth).   | Holder or `Administrators` | `users set-password`     |
| `POST /users/{user_id}/deactivate`             | Sets `is_active` false and ends open sessions (ADR-0077).                                                                 | `Administrators`           | `users deactivate`       |
| `POST /users/{user_id}/reactivate`             | Sets `is_active` true again. Sessions ended by deactivation stay ended (ADR-0085).                                        | `Administrators`           | `users reactivate`       |
| `POST /users/{user_id}/display-name`           | Changes a local account’s display name (ADR-0086). Accounts without a local login return 404.                             | Holder or `Administrators` | `users set-display-name` |
| `PUT /users/{user_id}/local-groups/{group}`    | Adds a `local` membership (ADR-0003).                                                                                     | `Administrators`           | `groups add`             |
| `DELETE /users/{user_id}/local-groups/{group}` | Removes a `local` membership.                                                                                             | `Administrators`           | `groups remove`          |
| `POST /users/{user_id}/sessions/revoke`        | Revokes all open sessions of a user. Body requires `reason` (ADR-0046).                                                   | `Administrators`           | `sessions revoke`        |
| `GET /system-events`                           | Lists the system log (ADR-0043).                                                                                          | `Administrators`           | `system-events list`     |

`GET /system-events` returns `items` and `next_cursor`. Each entry includes
`id`, `type`, `actor`, `occurred_at` (UTC), `payload` and `schema_version`. The
newest events come first. Use the cursor unchanged for the next page. A null
cursor means the end of the list. An invalid cursor returns 422. Only
administrators may read the log, including subsequent pages.

`POST /users/{user_id}/sessions/revoke` requires engine authentication,
`X-Prozesswerk-Request: 1`, an `Idempotency-Key` of 1–255 characters and a JSON
`reason` of 1–1024 characters. Neither key nor reason can be blank. A NUL
character in the reason or a local username returns 422. The response is
`{"revoked": 2}` for two sessions. The same administrator can repeat the request
with the same key to retrieve the count. Changing the reason or target with the
same key returns 409 until expiry. The default retention is 24 hours.

`POST /users/{user_id}/deactivate` takes the same headers and a JSON `reason` of
1–1024 characters. The response is `{"changed": true}`, or `{"changed": false}`
when the account is already inactive. It returns 409 `user_has_waiting_tasks`
while the account holds a waiting task, and `last_active_administrator` for the
last administrator with an enabled login method. Reassign the waiting tasks,
then repeat the request.

## Queue (`operations`, planned)

| Method and path                      | Purpose                                                                                                                                            | Who              | CLI           |
| ------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------- | ------------- |
| `GET /queue/jobs?state=&older_than=` | Lists jobs with age, run, step, attempt count, next attempt and last error class (US-SVC-05). `state` and `older_than` (ISO 8601 duration) filter. | `Administrators` | `queue list`  |
| `GET /queue/jobs/{id}`               | One job, with its event references.                                                                                                                | `Administrators` | `queue show`  |
| `POST /queue/jobs/{id}/run`          | Makes a waiting job run now.                                                                                                                       | `Administrators` | `queue retry` |
| `POST /queue/prune`                  | Deletes finished jobs older than the given age. Dry run unless `"confirm": true`.                                                                  | `Administrators` | `queue prune` |
| `GET /queue/check`                   | Lists active runs with no pending job. Changes nothing.                                                                                            | `Administrators` | `queue check` |

## Exemptions from the CLI rule

- `GET /openapi.json`: machine-readable API description for client tools.
- `GET /auth/login`, `GET /auth/callback`: browser redirects, not commands.
- `GET /healthz` and `GET /readyz`: unauthenticated load balancer probes at the
  server root. Both return 200 with an empty body on success. Readiness returns
  503 if the database cannot report the expected migration revision.
- `admin bootstrap` and migrations: they run without the API (ADR-0009).

## Example: starting a run

```http
POST /api/v1/runs
Authorization: Bearer <access_token>
X-Prozesswerk-Request: 1
Idempotency-Key: 7f3cbdec-082a-4f60-b76a-3bad099827da
Content-Type: application/json

{ "definition_id": "3b1e438f-8ca6-46ce-a618-d7e075193921" }
```

```json
{
  "id": "9a02efbc-44ea-4607-8969-965256628975",
  "definition_id": "3b1e438f-8ca6-46ce-a618-d7e075193921",
  "status": "running",
  "head_seq": 3,
  "starter_id": "a28cfed5-76f1-448b-94df-63bd99c2a52c",
  "started_at": "2026-12-14T09:00:00Z",
  "completed_at": null,
  "active_steps": [
    {
      "id": "draft",
      "name": "Draft",
      "deadline_at": null,
      "waiting_on": [
        {
          "id": "a28cfed5-76f1-448b-94df-63bd99c2a52c",
          "display_name": "Jane"
        }
      ]
    }
  ],
  "results": []
}
```

If the caller does not match the start rule, the server returns 403. If it
cannot resolve the first actor, it returns 422 and does not create a run.

A definition may declare a start form (`pw:startForm`, ADR-0079). Kickoff values
are checked against it, as task submissions are. For example,
`"kickoff": { "note": "Urgent", "first_participant": "finance" }` chooses the
actor of the first step from the declared participants. A start form can also
pick people from a group (ADR-0110). Send user IDs from the definition's
`candidates`. Anyone who is not an active member returns 422 with field code
`not_member`. Values are stored, and the run records the reference, not the
values. Kickoff values for a definition with no start form return 422 with field
code `unexpected`. Invalid values return 422 with `fields`, and no run is
created.

## Problem types

Errors are RFC 9457 problem details (ADR-0073). An error with its own meaning
has the type `https://prozesswerk.example/problems/<name>`. Other errors use
`about:blank` and mean only their HTTP status.

| Name                         | Status | Meaning and what to do                                                                                        |
| ---------------------------- | ------ | ------------------------------------------------------------------------------------------------------------- |
| `idempotency_conflict`       | 409    | The `Idempotency-Key` was used for a different request. Do not resubmit.                                      |
| `stale_revision`             | 409    | `head_seq` is outdated. Read the task again and let the person review it.                                     |
| `run_not_running`            | 409    | The run has ended, so nothing more can be submitted or cancelled. A cancelled or archived run cannot go back. |
| `step_not_done`              | 409    | The run can go back only to a finished step. Read the progress again.                                         |
| `step_has_no_actor`          | 409    | Nobody who could do the step again has an active account.                                                     |
| `too_few_actors`             | 409    | The next step needs more people than are active. Add members, then try again.                                 |
| `no_revert`                  | 409    | There is no revert left to undo.                                                                              |
| `work_since_revert`          | 409    | Someone has worked on a reopened step. An administrator can still undo the revert.                            |
| `actor_inactive`             | 409    | A task would return to someone whose account is not active.                                                   |
| `run_not_cancelled`          | 409    | A running run cannot be archived. Cancel the run first.                                                       |
| `run_already_archived`       | 409    | The run is archived already. Nothing more to do.                                                              |
| `use_own_submission`         | 409    | A proxy submission named your own task. Submit it without a reason (ADR-0083).                                |
| `already_submitted`          | 409    | You already submitted this task.                                                                              |
| `deadline_passed`            | 409    | The due date has passed, and the step is about to go to other people or to end (ADR-0131).                    |
| `activation_closed`          | 409    | The step closed before your submission, for example another member signed off.                                |
| `superseded_definition`      | 409    | A newer version of the definition exists. Start the latest one.                                               |
| `process_archived`           | 409    | The process is archived. Deploy it again to restore it (ADR-0128).                                            |
| `base_superseded`            | 409    | Someone deployed a newer version than the one you edited. Compare your changes with it (ADR-0108).            |
| `process_exists`             | 409    | A process with this name exists, and `base=none` asked for a new one (ADR-0108).                              |
| `username_taken`             | 409    | An account with this username exists.                                                                         |
| `group_taken`                | 409    | A group with this name exists.                                                                                |
| `last_active_administrator`  | 409    | The change would leave no administrator who can log in.                                                       |
| `user_has_waiting_tasks`     | 409    | Reassign the account’s waiting tasks, then deactivate it again.                                               |
| `user_closes_open_vote`      | 409    | An open vote waits for this person alone (ADR-0129). Have it closed, then deactivate the account.             |
| `current_password_incorrect` | 403    | The current password is wrong. Repeated failures are limited.                                                 |
| `preferences_limit`          | 422    | The settings would exceed 16 KiB, or the person has settings for 10 interfaces already (ADR-0119).            |
| `invalid_request`            | 422    | `fields` maps each invalid field to an error code.                                                            |
| `webhook_exists`             | 409    | A webhook with this name exists. Change it, or choose another name.                                           |
| `webhook_process_unknown`    | 422    | The webhook is restricted to a definition that was never deployed.                                            |
| `webhook_secret_required`    | 422    | `field` names a secret that cannot be kept. Set it again or leave it out (ADR-0112).                          |
| `webhook_target_refused`     | 422    | The host of the webhook URL does not resolve only to public addresses (ADR-0093).                             |
| Definition errors            | 422    | For example `invalid_archive`. See [Definitions](#definitions-processes).                                     |

```json
{
  "type": "https://prozesswerk.example/problems/stale_revision",
  "title": "Conflict",
  "status": 409
}
```

## Design decisions for planned features

- **Revert and reopen share one endpoint.** The run's status decides which it
  is.
- **Proxy votes use the task route.** The caller decides whether it is a proxy
  by who they are, and a reason is then required.
- **Resolution sits under the activation.** The attempt has no id of its own;
  its key is the activation and attempt number.
- **Webhook secrets appear only once** at creation or rotation.
- **Administrators can see every notification** through `GET /notifications`.
- **Webhook secrets rotate with a 24-hour overlap.** Both secrets are valid
  during it.
- **Idempotency keys are not listed.** They are stored with a retention period
  and removed by a queue job.
