# Data model

Status: draft, built one area at a time. Each area is added when the
walkthroughs that use it are complete.

Areas, in order:

1. Definitions and runs (this section).
2. Activations and completion.
3. Tasks and submissions.
4. Data records.
5. Queue and notifications.
6. Identity and sessions (already specified in `auth.md`, to be transcribed
   here).
7. System log (ADR-0043).

Conventions:

- Primary keys are UUIDs. Public ids (run, task) are UUIDs so they cannot be
  guessed from sequence numbers (ADR-0019).
- Event types and states are text columns with CHECK constraints, generated from
  one source in code (ADR-0031).
- Timestamps are `timestamptz`, stored in UTC (ADR-0028).
- Payloads are `jsonb` with a `schema_version` field.
- Projections are marked as such. They can be rebuilt from the event log.
- Text marked **Planned** describes behaviour the code does not have yet.

## 1. Definitions and runs

### definition

Immutable. One row per deployed version (ADR-0014).

| Column        | Type                    | Notes                                                                                     |
| ------------- | ----------------------- | ----------------------------------------------------------------------------------------- |
| `id`          | uuid, primary key       |                                                                                           |
| `name`        | text                    | Human name of the process.                                                                |
| `version`     | integer                 | Starts at 1 per name.                                                                     |
| `bundle_hash` | text                    | SHA-256 over the bundle. Not unique: a restored version repeats an older hash (ADR-0014). |
| `deployed_by` | uuid, references `user` | Member of `Designers` or `Administrators` at deployment.                                  |
| `deployed_at` | timestamptz             |                                                                                           |

Constraints: unique `(name, version)`.

### archived_process

The names of archived processes (ADR-0128). `name` is the primary key and
matches `definition.name`. The row covers all versions, and deploying the
process again deletes it. The system log holds who archived it and when.

### definition_file

The files of a bundle, stored by hash (ADR-0048).

| Column          | Type                          | Notes                                                                                     |
| --------------- | ----------------------------- | ----------------------------------------------------------------------------------------- |
| `definition_id` | uuid, references `definition` | Primary key with `path`.                                                                  |
| `path`          | text                          | Relative path in the bundle, for example `process.bpmn` or `templates/task_assigned.txt`. |
| `sha256`        | text                          |                                                                                           |
| `content`       | bytea                         | Size-capped at deploy.                                                                    |

### definition_declared_webhook

Declared webhook names and their event types (ADR-0049, ADR-0093). Written at
deployment. Primary key `(definition_id, name)`. `name` matches
`[a-z][a-z0-9-]{0,62}`. `event_types` is a non-empty array. Each entry is a
value of `event.type`, or an event type that names a step, `::` and a step ID
(ADR-0112). The database refuses any other value. Deployment checks that the
step exists.

### definition_participant

The declared participants of a definition (ADR-0052). Primary key
`(definition_id, name)`.

| Column | Type                              | Notes                                                                             |
| ------ | --------------------------------- | --------------------------------------------------------------------------------- |
| `name` | text                              | The participant name steps refer to.                                              |
| `kind` | enum: `person`, `group`, `people` |                                                                                   |
| `ref`  | uuid, nullable                    | User or group ID resolved at deployment (ADR-0052). Null for `people` (ADR-0115). |

A `people` participant has a null `ref`, and the database refuses any other
combination. Its users are in `definition_member`.

### definition_member

The users a people list names, bound at deployment (ADR-0115). Primary key
`(definition_id, name, user_id)`. `(definition_id, name)` references
`definition_participant`, so only a `people` participant has members. `user_id`
references `user`.

### definition_start_rule

Who may start a definition (ADR-0035). One row per rule. Rules are copied at
deployment, so they never change for a given definition.

| Column          | Type                                                   | Notes                                           |
| --------------- | ------------------------------------------------------ | ----------------------------------------------- |
| `definition_id` | uuid, references `definition`                          |                                                 |
| `kind`          | enum: `group`, `person`, `people`, `any_authenticated` |                                                 |
| `ref`           | text, nullable                                         | Participant name. Null for `any_authenticated`. |

Primary key: `id` (UUID). A unique constraint on `(definition_id, kind, ref)`
treats nulls as equal. This permits one `any_authenticated` rule.

### run

A run of one definition (ADR-0014). The current state is a projection,
rebuildable from events.

| Column          | Type                                                                       | Notes                                                                                                                                                                     |
| --------------- | -------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`            | uuid, primary key                                                          |                                                                                                                                                                           |
| `definition_id` | uuid, references `definition`                                              | Pinned for life. Never updated.                                                                                                                                           |
| `starter_id`    | uuid, references `user`                                                    | Set at start. Never updated.                                                                                                                                              |
| `name`          | text, nullable, 1 to 120 characters                                        | Set by the starter at start or later (ADR-0102). Changes are `RunRenamed` events.                                                                                         |
| `status`        | enum: `running`, `completed`, `cancelled`, `archived`. `parked` is planned | Projection.                                                                                                                                                               |
| `park_reason`   | enum, nullable                                                             | Planned. Set while `status` is `parked`. Values: `ServiceExhausted`, `ActorResolutionFailed`, `InvalidCompletion`, `InvalidQuorum`, `NoRouteAvailable`, `OutcomeUnknown`. |
| `head_seq`      | integer                                                                    | Sequence number of the last event. Used to order writes (see below).                                                                                                      |
| `started_at`    | timestamptz                                                                |                                                                                                                                                                           |
| `kickoff_ref`   | uuid, nullable, references `data_record`                                   | Kickoff data, if the start form was used (ADR-0079). Set once, in the start transaction.                                                                                  |
| `completed_at`  | timestamptz, nullable                                                      | Planned: cleared when a completed run is reopened (ADR-0038). The history stays in the events.                                                                            |

Planned constraint: `park_reason` is null unless `status = 'parked'`.

### event

Append-only (ADR-0013). The application role has no update or delete rights on
this table (ADR-0031).

| Column          | Type                              | Notes                                                                                                   |
| --------------- | --------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `run_id`        | uuid, references `run`            |                                                                                                         |
| `seq`           | integer                           | Primary key with `run_id`.                                                                              |
| `type`          | text, CHECK                       | One value per event in `processes.md`, generated from one source. Today the CHECK allows seven of them. |
| `payload`       | jsonb                             | Includes `schema_version`. References data by id, never holds form values (ADR-0024).                   |
| `definition_id` | uuid, references `definition`     | The definition in force when the event was written.                                                     |
| `actor_id`      | uuid, nullable, references `user` | The user who caused the event. Null for system-caused events such as timers.                            |
| `session_id`    | uuid, nullable                    | Engine session that made the request, where one exists.                                                 |
| `recorded_at`   | timestamptz                       |                                                                                                         |

Primary key: `(run_id, seq)`. This is the concurrency guard: two writers cannot
both record sequence number _n_.

### command_receipt

The original run view for one actor's retry key, without form data. A retried
command gets the same result.

| Column        | Type                                 | Notes                                   |
| ------------- | ------------------------------------ | --------------------------------------- |
| `actor_id`    | uuid, references `user`, primary key | Primary key with `operation` and `key`. |
| `operation`   | text, primary key                    | The command name.                       |
| `key`         | uuid, primary key                    | The client's idempotency key.           |
| `fingerprint` | bytea                                | Identifies the request.                 |
| `result`      | json                                 | The run view returned the first time.   |
| `expires_at`  | timestamptz                          |                                         |

### deployment_receipt

The version returned for a deployment key.

| Column          | Type                                            | Notes |
| --------------- | ----------------------------------------------- | ----- |
| `actor_id`      | uuid, references `user`, primary key with `key` |       |
| `key`           | uuid, primary key                               |       |
| `definition_id` | uuid, references `definition`                   |       |
| `expires_at`    | timestamptz                                     |       |

## Decisions made in this section

- **Writes to a run are serialised.** Today only submissions lock the run row
  (`submit()` in `processes/execution.py`). The rule for all writes is: a
  transaction that appends events locks the run row (`SELECT ... FOR UPDATE`),
  reads `head_seq`, and writes the next sequence numbers. The primary key on
  `event` is the backstop, not the mechanism. This is the reason `head_seq`
  exists.
- **`status` and `park_reason` are stored, not derived.** (`park_reason` is
  planned.) They are projections, updated in the same transaction as the event
  that changes them. Replay must rebuild them to the same values (ADR-0013).
- **`definition_id` is on the run and on every event.** It is redundant on
  purpose. An event can be read on its own without joining to the run.
- **Cancellation closes waiting tasks, not activations (ADR-0087).** Tasks
  become `cancelled` with the settling rule, and the activations stay open. A
  cancelled run has no `completed_at`. Archiving changes only the status. It
  keeps every event, and the `completed_at` of a completed run.

## Open questions for this section

- Whether `park_reason` should be an enum shared with the event payloads, so a
  reason cannot be spelled two ways.
- Whether `definition` should hold the parsed process graph, or only the XML,
  with parsing done on load. Leaning towards XML only, since SpiffWorkflow
  parses it (ADR-0015).

## 2. Activations and completion

Each activation tracks the work required for one step. Planned: if the step
calls for a vote, the activation also holds its single voting round (ADR-0044,
ADR-0062).

### run_appointee

A person picked in one of a run's forms (ADR-0092, ADR-0109). It is a projection
of the `named` payload of `RunStarted` and `TaskSubmitted`, so it can be rebuilt
from events.

| Column      | Type                    | Notes                                                                   |
| ----------- | ----------------------- | ----------------------------------------------------------------------- |
| `run_id`    | uuid, references `run`  | Part of the primary key.                                                |
| `user_id`   | uuid, references `user` | Part of the primary key.                                                |
| `first_seq` | integer                 | Sequence number of the `RunStarted` or `TaskSubmitted` that named them. |

### activation

One occurrence of a step within a run. User tasks have, and planned service
tasks will have activations.

| Column                 | Type                                                                                                                                                                                                                      | Notes                                                                                                                                                       |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`                   | uuid, primary key                                                                                                                                                                                                         |                                                                                                                                                             |
| `run_id`               | uuid, references `run`                                                                                                                                                                                                    |                                                                                                                                                             |
| `step_id`              | text                                                                                                                                                                                                                      | The BPMN element id in the pinned definition.                                                                                                               |
| `kind`                 | enum: `user_task` (`service_task` is planned)                                                                                                                                                                             |                                                                                                                                                             |
| `parent_activation_id` | uuid, nullable, references `activation`                                                                                                                                                                                   | The activation whose completion caused this one (causal link, ADR-0013). Null when the activation was opened by an event rather than by another activation. |
| `caused_by_seq`        | integer, nullable                                                                                                                                                                                                         | Sequence number of the event that opened this activation when no parent activation exists: `RunStarted` for the first step, `RunReverted` for a revert.     |
| `reverted_seq`         | integer, nullable                                                                                                                                                                                                         | Sequence number of the `RunReverted` or `RevertUndone` that set this activation aside (ADR-0124). Null for the one that counts.                             |
| `status`               | enum: `open`, `closed`                                                                                                                                                                                                    |                                                                                                                                                             |
| `close_reason`         | enum, nullable: `completion` for ordinary work, `quorum` for a voting step, `answered` if everyone voted without reaching quorum, `manual_close`. Planned: `deadline`, `forced`, `service_completed`, `service_exhausted` | How it closed. Set when `status` is `closed`. Matches the `ActivationClosed` reason, or the service outcome.                                                |
| `outcome`              | enum, nullable: `ok`, `veto`, `expired`. Planned: `forced`, `exhausted`                                                                                                                                                   | The routing outcome.                                                                                                                                        |
| `next_attempt_at`      | timestamptz, nullable                                                                                                                                                                                                     | Planned. Service tasks only. The next scheduled attempt, set by `RetryScheduled`.                                                                           |
| `actor_source`         | enum: `participant`, `starter`, `field` today. Planned: `previous`                                                                                                                                                        |                                                                                                                                                             |
| `participant`          | text                                                                                                                                                                                                                      | The declared participant name, for `participant` (ADR-0052). Null for `starter` and `field`.                                                                |
| `completion_expr`      | text                                                                                                                                                                                                                      | Required. The rule as written: `one`, `majority`, `all`, `count(n)` or `percent(p)`. Planned: other CEL expressions.                                        |
| `completion_result`    | integer                                                                                                                                                                                                                   | How many actors the rule needs, fixed when the step opens (CHECK `>= 1`).                                                                                   |
| `date_defaults`        | jsonb, nullable                                                                                                                                                                                                           | Date suggestions by field name, fixed when the activation opens (ADR-0113).                                                                                 |
| `deadline_at`          | timestamptz, nullable                                                                                                                                                                                                     | Calendar instant (ADR-0028). A boundary timer sets it when the activation opens. A reopened step keeps it (ADR-0125).                                       |
| `count_total`          | integer, default 0                                                                                                                                                                                                        | Number of `count` submissions.                                                                                                                              |
| `closers`              | uuid[], nullable                                                                                                                                                                                                          | Who may close the vote, fixed when it opens (ADR-0129). Null if it closes by itself.                                                                        |
| `activated_at`         | timestamptz                                                                                                                                                                                                               |                                                                                                                                                             |
| `closed_at`            | timestamptz, nullable                                                                                                                                                                                                     |                                                                                                                                                             |

Constraints (partial unique index: PostgreSQL-specific, isolated per ADR-0053):

- `close_reason` and `closed_at` are set if and only if `status = 'closed'`.
- Every closed activation has an `outcome`, today always `ok`.
- `outcome` values match `kind`: user task outcomes for `user_task`, service
  outcomes for `service_task`.
- **At most one open activation per step per run.** A partial unique index on
  `(run_id, step_id)` where `status = 'open'` and `reverted_seq` is null.
  Parallel branches have different step ids, so they are not affected. A step
  that was set aside while open does not count.

### service_attempt

Planned. One row per call attempt (ADR-0021, ADR-0042).

| Column            | Type                                                  | Notes                                                                             |
| ----------------- | ----------------------------------------------------- | --------------------------------------------------------------------------------- |
| `activation_id`   | uuid, references `activation`                         |                                                                                   |
| `attempt_no`      | integer                                               | Primary key with `activation_id`.                                                 |
| `idempotency_key` | text                                                  | Stable across attempts of one activation.                                         |
| `started_seq`     | integer                                               | Sequence number of `ServiceAttemptStarted`.                                       |
| `ended_seq`       | integer, nullable                                     | Null while in progress, or lost (`OutcomeUnknown`).                               |
| `result`          | text, nullable                                        | `ok`, `retryable_error`, `terminal_error`.                                        |
| `error_class`     | text, nullable                                        | Set for errors.                                                                   |
| `result_ref`      | uuid, nullable, references `data_record`              | Set for success. The result lives in the data table (ADR-0024).                   |
| `resolution`      | enum, nullable: `supplied_result`, `confirmed_failed` | Set by `UnknownOutcomeResolved` for an attempt whose outcome was lost (ADR-0042). |
| `resolved_by_id`  | uuid, nullable, references `user`                     | The reconciling actor.                                                            |
| `resolved_seq`    | integer, nullable                                     | Sequence number of `UnknownOutcomeResolved`.                                      |

### How the causal links are used

- **What a revert sets aside** follows from the definition, not from these
  links: the target and every step after it (ADR-0124).
- **Start.** The first step's activation has no parent. Its `caused_by_seq` is
  the `RunStarted` sequence number.

## Decisions made in this section

- **Rounds are folded into activations (ADR-0044).** One table fewer, and votes
  attach to the activation.
- **`close_reason` is kept separate from `outcome`.** The close reasons record
  how a user task closed, so `ActivationClosed` has a column to live in. A
  revert changes neither (ADR-0124).
- **Reverts open new activations,** and `caused_by_seq` links each one to the
  revert event.
- **Projections are marked.** `count_total` can be rebuilt from submissions.

## Open questions for this section

- The actor set for an activation is in the task area (next). It is recorded in
  `StepActivated`, but the rows live in `task`.
- Whether `caused_by_seq` should instead be a foreign key to `event`. A
  composite key `(run_id, seq)` would allow it. Leaning towards the composite
  key.

## 3. Tasks and submissions

One `task` row per actor per activation (ADR-0017, ADR-0044). The task holds the
actor’s submission. Each actor submits at most once per activation. The event
log keeps the full history, and this row is the projection used for worklists
and task views.

### task

| Column            | Type                                                             | Notes                                                                                                                                                                                |
| ----------------- | ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `id`              | uuid, primary key                                                | The public id, used in the API (ADR-0047). Random, not guessable.                                                                                                                    |
| `activation_id`   | uuid, references `activation`                                    |                                                                                                                                                                                      |
| `actor_id`        | uuid, references `user`                                          | The one actor this row is for.                                                                                                                                                       |
| `status`          | enum: `waiting`, `submitted`, `cancelled`. Planned: `reassigned` |                                                                                                                                                                                      |
| `choice`          | enum, nullable: `count`, `note`, `veto`                          | Set when `status = 'submitted'`.                                                                                                                                                     |
| `source`          | enum, nullable: `self`, `proxy`                                  | Set on submission.                                                                                                                                                                   |
| `submitted_by_id` | uuid, nullable, references `user`                                | Set on submission. Equals `actor_id` for the actor’s own submission; the process owner for a proxy vote (planned, ADR-0041), or the administrator for a proxy submission (ADR-0083). |
| `reason`          | text, nullable                                                   | Required for a proxy submission (ADR-0083). Planned for a proxy vote (ADR-0041).                                                                                                     |
| `data_ref`        | uuid, nullable, references `data_record`                         | The data submitted with the task, if the step asked for any.                                                                                                                         |
| `submitted_seq`   | integer, nullable                                                | Sequence number of the `TaskSubmitted` event.                                                                                                                                        |
| `created_seq`     | integer                                                          | Sequence number of the `StepActivated` event that created the row. `TaskReassigned` is planned.                                                                                      |
| `closed_seq`      | integer, nullable                                                | Sequence number of the event that closed the row: `StepCompleted`, `TaskReassigned` (planned), or the close that cancelled it.                                                       |

Constraints:

- `choice` and `submitted_seq` are set if and only if `status = 'submitted'`.
- `source = 'proxy'` if and only if `submitted_by_id` differs from `actor_id`.
- `reason` is set when `source = 'proxy'`.
- **One live row per actor per activation.** A partial unique index on
  `(activation_id, actor_id)` where `status in ('waiting', 'submitted')`. A row
  closed as `reassigned` or `cancelled` does not block a later row for the same
  actor.
- **Worklist.** An index on `(actor_id, status)` serves "my open tasks".

### Rules that use these rows

- **Completion.** `count_total` on the activation counts rows with
  `choice = 'count'`, and is set when the activation closes. The round closes
  when that count reaches `completion_result` (ADR-0062). The outcome is `veto`
  if any row has `choice = 'veto'` (ADR-0040).
- **Settling.** When an activation settles, its rows still `waiting` become
  `cancelled`, with `closed_seq` set to the settling event. This is a projection
  rule, not a separate event. Replay applies it at the same point, so no
  `TasksCancelled` event is needed.
- **Reassignment (planned; ADR-0052 and ADR-0065).** The removed actor's row
  becomes `reassigned`, and each added actor gets a new `waiting` row. Both rows
  reference the same `TaskReassigned` sequence number.
- **Access.** A request for the task checks that the caller is `actor_id` and
  that `status = 'waiting'`. Both are checked again at submit time (ADR-0019).

## Decisions made in this section

- **The submission lives on the task row.** `submitted_seq` links it to
  `TaskSubmitted`. The activation stores the expression and result for either
  completion or voting quorum. A veto changes the outcome, not the close reason.
- **Reassignment never reuses a row.** Each change creates history. The partial
  unique index is what allows an actor to be removed and later re-added.
- **Cancellation is derived, not recorded as an event.** It follows from
  settling, and replay reproduces it.
- **The public id is the task id.** One identifier serves the URL and the row,
  so there is no second mapping to get wrong.

## Open questions for this section

- Resolved: an actor’s own submission repeats `actor_id` in `submitted_by_id`.
  The constraint keeps it honest, and queries stay simple.
- Resolved (planned): a task inherits the activation's deadline. It has no
  column of its own.

## 4. Data records

Form values and kickoff data live here, separate from events (ADR-0024). Service
results are planned. An event references a record by id. Planned: if the record
is gone, the event reads as redacted, and the event itself is unchanged.

### data_record

Immutable once written. The application role has no update rights on this table.

| Column           | Type                                                             | Notes                                                                                |
| ---------------- | ---------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `id`             | uuid, primary key                                                |                                                                                      |
| `run_id`         | uuid, references `run`                                           | Scopes the record to its process, so redaction and later retention can work per run. |
| `kind`           | enum: `kickoff`, `form_submission` (`service_result` is planned) |                                                                                      |
| `body`           | jsonb                                                            | The values. Never returned by audit or event endpoints.                              |
| `schema_version` | integer                                                          |                                                                                      |
| `created_seq`    | integer                                                          | Sequence number of the event that produced the record.                               |
| `created_at`     | timestamptz                                                      |                                                                                      |

Each record is written with the event that causes it, in one transaction. A
record is never written without its event, and an event that references a record
can rely on the record existing unless it has been redacted.

### How records are used

- **Submissions.** One record per submission that has field values. A submission
  with no values writes no record. `task.data_ref` points to it. Planned: the
  collated output of a step is the map of its `count` rows' records, keyed by
  actor id, sorted by actor id (ADR-0018).
- **Prefill (planned).** The latest submission of the same actor for the same
  step in the previous activation: join `task` to `activation` on `step_id`,
  filtered to the actor and the most recent `activated_at` before the current
  activation (ADR-0037).
- **Service results (planned).** `service_attempt.result_ref` points to the
  record. Replay uses the recorded result and never calls the tool again.
- **Kickoff.** `run.kickoff_ref` points to the kickoff record
  (`kind = 'kickoff'`), if the start form was given values (ADR-0079).

### Field hashes

Field hashes are not stored here. Planned: they belong in the event payload, so
that an audit can check a value against the event even after its record is
redacted. Each hash is SHA-256 over the canonical JSON encoding of the field
value.

### Redaction (planned)

Planned: redacting a record deletes its row. No other row changes. A
`DataRedacted` system event records who did it and when, with the record id and
no values. Retention policy is deferred (ADR-0024), but the mechanism is planned
from the start.

### Access

Form values and results are readable only through a database role used by the
deliverables endpoint (ADR-0066). Match the record ID, run ID and submission
sequence before returning any fields. Audit and event endpoints never use that
role, so an auditor reads events and hashes, not values (US-AUD-03).

## Decisions made in this section

- **One record per submission,** not one per field. A submission is the unit an
  actor signed.
- **Records are immutable.** Planned: the only deletion is redaction, the one
  the redaction rule allows.
- **Each record is written in the same transaction as its event.**
- **Hashes are kept on the event,** so audit never needs the value.

## Open questions for this section

- Who may redact, and whether that needs a standing role or only the
  `Administrators` group. Leaning towards `Administrators`, with every redaction
  recorded in the system log.
- Whether `DataRedacted` should be added to the system log events list in
  ADR-0043. It should, if the answer above holds.

## 5. Queue, scheduled work and notifications

Partly built: the webhook outbox and the job that delivers it (ADR-0093). The
escalation table, email and pruning are planned.

### The job queue is not ours

PgQueuer owns its own tables. We do not design or write them. Jobs are enqueued
through its API, on the same database connection as the event transaction, so a
job and its event commit or roll back together (ADR-0020, ADR-0030). The
prototype check confirms this. Planned: pruning finished jobs uses the library's
API, through the CLI. No ADR decides this yet.

Rules for jobs:

- **Jobs are hints, not truth.** A job carries a run id and an activation id.
  When it runs, it re-reads the database and does nothing if the state has moved
  on. For example, an escalation for a closed activation does nothing.
- **Cancellation is not required.** Because jobs re-check state, a job made
  redundant by a later event can simply run and exit.
- **Every job type is idempotent** under retry.

### escalation

Planned (ADR-0022, `0022-escalation-via-boundary-timers.md`). The strategies
scheduled for each boundary timer. Kept as a table so pending escalations are
visible to the CLI and to audit.

| Column          | Type                                                     | Notes                                                                                                                       |
| --------------- | -------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `activation_id` | uuid, references `activation`                            |                                                                                                                             |
| `ordinal`       | integer                                                  | Primary key with `activation_id`. Order of the strategies.                                                                  |
| `strategy`      | enum: `assign_person`, `assign_group`, `notify`, `route` | The catalogue is pending (ADR-0022, `0022-escalation-via-boundary-timers.md`). Values here are the strategies named so far. |
| `params`        | jsonb                                                    | The strategy's parameters, as written in the definition.                                                                    |
| `fire_at`       | timestamptz                                              | Calendar instant, UTC.                                                                                                      |
| `fired_seq`     | integer, nullable                                        | Set when `EscalationFired` is recorded. Null means pending.                                                                 |

### notification

Built for webhooks (ADR-0023, ADR-0093). The outbox. A row is written in the
event's transaction, and its delivery is queued in the same transaction. Rows
are kept until an administrator prunes them (ADR-0050). Pruning is planned. No
body is stored: the envelope is rebuilt from the event when it is sent. Email
columns are planned, and are not in the schema yet.

| Column             | Type                  | Notes                                                                                    |
| ------------------ | --------------------- | ---------------------------------------------------------------------------------------- |
| `id`               | uuid, primary key     | Also the delivery id (`webhook-id`).                                                     |
| `channel`          | text                  | Only `webhook` for now. Email is planned.                                                |
| `run_id`           | uuid                  | The run whose event caused the row. With `event_seq`, a foreign key to `event`.          |
| `event_seq`        | integer               | The event that caused it.                                                                |
| `process_name`     | text                  | The definition whose run caused the event.                                               |
| `webhook_name`     | text                  | The declared name.                                                                       |
| `reason`           | text, nullable        | `unbound` when the definition cannot use a webhook of that name. Such rows are `failed`. |
| `status`           | text                  | `pending` while a retry waits. `sent` is set only with `sent_at`.                        |
| `attempts`         | integer               | Attempts made. Starts at 0.                                                              |
| `last_error_class` | text, nullable        | Why the latest failed attempt failed. Kept after a later success.                        |
| `created_at`       | timestamptz           |                                                                                          |
| `sent_at`          | timestamptz, nullable | Set when `status` is `sent`.                                                             |

Constraints:

- **Webhooks:** unique `(process_name, webhook_name, run_id, event_seq)`. One
  delivery per receiver per event, so a re-run never duplicates one.
- **Unbound rows are never pending.** They record the gap and are not sent.
- **Email (planned):** unique `(recipient_id, task_id, template)`. A reminder
  for the same task uses a new template key, so it is not blocked.

### webhook

An endpoint of the deployment that definitions name (ADR-0112).

| Column         | Type           | Notes                                                                                   |
| -------------- | -------------- | --------------------------------------------------------------------------------------- |
| `name`         | text           | Primary key. The declared name, `[a-z][a-z0-9-]{0,62}`. It cannot change.               |
| `description`  | text           |                                                                                         |
| `url`          | text           | HTTPS. The host must resolve only to public addresses, checked on save and at delivery. |
| `process_name` | text, nullable | The only definition that may use the webhook. Null means all of them.                   |
| `updated_at`   | timestamptz    | Webhooks change without a new version of a definition.                                  |

### webhook_value

The secrets, headers and query parameters of a webhook. Primary key
`(webhook_name, kind, name)`. Rows are deleted with their webhook.

| Column         | Type                       | Notes                                                                                                  |
| -------------- | -------------------------- | ------------------------------------------------------------------------------------------------------ |
| `webhook_name` | text, references `webhook` |                                                                                                        |
| `kind`         | text                       | `signing`, `bearer`, `header` or `query`.                                                              |
| `name`         | text                       | The header or parameter name. Empty for `signing` and `bearer`.                                        |
| `value`        | text, nullable             | A plain value. Never set for `signing` and `bearer`.                                                   |
| `ciphertext`   | bytea, nullable            | A secret value: nonce and AES-256-GCM ciphertext, bound to the webhook, kind and name. Never returned. |
| `key_id`       | text, nullable             | The key ring entry that sealed the secret (ADR-0054). Set only with `ciphertext`.                      |

### webhook_subscription

System webhooks only (ADR-0043). Owner must be in `Administrators`.

| Column              | Type                    | Notes             |
| ------------------- | ----------------------- | ----------------- |
| `id`                | uuid, primary key       |                   |
| `owner_id`          | uuid, references `user` |                   |
| `url`               | text                    | As for `webhook`. |
| `auth_mode`         | enum: `hmac`, `bearer`  |                   |
| `secret_ciphertext` | bytea                   | As for `webhook`. |
| `created_at`        | timestamptz             |                   |
| `disabled_at`       | timestamptz, nullable   |                   |

## Decisions made in this section

- **We never write the queue's tables directly.** The queue library owns them.
- **Jobs re-check state.** This removes the need to cancel jobs when state
  moves.
- **Notifications are an outbox, and carry no bodies.** Content is rebuilt at
  send time, so a notification row holds nothing private.
- **Escalations are a table,** so an unfired escalation is visible, and the CLI
  can list it.
- **Webhook secrets are encrypted at rest** and shown once.

## Open questions for this section

- None for webhook secrets. The key comes from the existing key ring (ADR-0093).
