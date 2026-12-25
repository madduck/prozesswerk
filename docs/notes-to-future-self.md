# Notes to future self

Things we decided to revisit, verify or defer. Each item says what triggers it
and what to do. Move an item out of this file when it is resolved, and record
the outcome in the relevant ADR or spec.

## Verify before relying on them

- **Worker recovery.** PgQueuer redelivery passed (ADR-0020). Before enabling
  service tasks, kill the worker after recording a call start. Verify that
  redelivery creates a reconciliation task instead of repeating the call.
- **Camunda and Flowable.** ADR-0027 assumes they are too heavy. This is
  untested. Trigger: a SpiffWorkflow workaround exceeds its stated cost. Action:
  evaluate both before adding more workarounds.

## Open question: deleting archived runs (ADR-0087)

The request asked for archived runs to be deleted. ADR-0087 archives them
instead, because events are append-only (ADR-0013). The application role has no
delete right on `event` or `run` (migration `0014`, and ADR-0031). A delete has
to choose one of these options:

- **Delete the projections only.** Remove the `run`, `activation`, `task` and
  `data_record` rows and keep the events. Replay and the run pages stop working
  for those runs, and the events point at a run row that no longer exists.
  Decide how the foreign keys and replay behave first.
- **Redact.** Remove the form values and keep the events, as ADR-0024 does for
  data records. The run stays readable, but its values disappear. The run stays
  in the list, so this does not delete it.
- **Keep archive as the end state.** Archived runs stay in the database and out
  of the default list, as ADR-0087 has it.

Decision needed. Trigger: the first request to remove an archived run, or a
retention rule that requires it.

## Deferred on purpose

- **Deadline-relative dates (ADR-0113).** When ADR-0103 sets a deadline at
  activation, allow `{"days_before_deadline": 2}` on tasks with a deadline.
  Subtract a non-negative number of calendar days from the original local
  deadline date. Zero means the deadline date. Reject this rule on start forms
  and steps without a deadline.

- **Early visibility per step (ADR-0106).** The declared participant of a step
  is stored per participant, not per step. A participant reused by a later step
  stops making the run visible once its first step opens. Trigger: a process
  that reuses a participant and needs its later step to show the run early.
  Action: store the step binding in a table and migrate, then change
  `_declared_ahead`.
- **Form data retention and erasure.** Deferred by decision. The data table is
  separate from events so this can be added later (ADR-0024). Trigger: first
  real personal data in production, or a compliance request.
- **Replay after redaction.** Not supported. Replay is a debugging tool
  (ADR-0013). Revisit only if an audit requirement needs replay of redacted
  runs.
- **Business-hours deadlines.** Not supported (ADR-0028). Trigger: a process
  that must not run its clock outside working hours.
- **Hash-chain tamper evidence.** Not in this version (US-AUD-04). Trigger: an
  auditor asks for verifiable immutability.
- **Urgent session revocation.** Trigger: the first time an administrator needs
  to revoke a session in a hurry.
- **Asymmetric engine tokens.** HS256 for now (ADR-0007). Trigger: another
  service must verify engine tokens.
- **Multi-tenancy.** One engine per organisation (ADR-0034). Trigger: the number
  of organisations makes separate deployments unmanageable.
- **CEL option A: wire the library into the engine.** Add `cel-expr-python` and
  `protobuf`, and verify the depth check (ADR-0056). The first voting cut uses
  built-in quorum names, checked at deploy, and does not wire the library in.
  Trigger: a designer needs a custom expression.
- **Escalation strategy catalogue.** Pending (ADR-0022). Trigger: the first
  process that needs an escalation the catalogue does not cover. Owner: whoever
  runs the processes.
- **Multiple strategies per timer.** Not specified (ADR-0022).
- **Voting-based rejection.** Not in this version (ADR-0018).
- **Loops and retry budgets.** Not in the subset. Trigger: a process needs a
  bounded retry of a user task. Revisit the loop guard then.
- **Other notification channels.** Email and webhooks only (ADR-0023). Trigger:
  a channel is needed that a webhook cannot serve.
- **Horizontal scaling.** Single worker (ADR-0025). Trigger: sustained queue
  backlog or the availability target being missed.

## Requested by the UI (Werkbank wishlist)

- **Deadlines in views.** Werkbank wants to show what is overdue and what the
  engine did about it. `TaskView` has `deadline_at`, and the task lists sort by
  it (ADR-0098), but nothing sets it yet. Trigger: timers land (implementation
  plan step 5, after the ADR-0022 strategy catalogue). Then add `deadline_at` to
  each active step in the run view, from the activation’s deadline. Extend
  US-RUN-14 and US-DIS-04 with the deadline criteria. Decide whether actors see
  that a step escalated. A reassignment or route already shows in `waiting_on`
  and the active steps, but only event readers see `EscalationFired`.

## Resolved while walking stories

- Deployment groups are `Designers` and `Administrators` (ADR-0035).
- A first step always has an actor, so a first step never parks (ADR-0036).

## Resolved while walking stories

- Reopening completed runs is allowed (ADR-0038).
- The starter may revert the immediately preceding step in either capacity
  (ADR-0038).
- Service tasks that cannot be repeated are marked `pw:reversible="false"`, and
  reverts past them are refused (ADR-0039).

## Open: escalation and webhooks

- **Boundary timers for escalation.** Not built. Timers are the only trigger for
  deadlines and escalations (ADR-0022). Trigger: the first process that needs a
  deadline or an escalation. The first strategies are closing the round and
  reassigning (ADR-0022, ADR-0043).
- **A worker that fires timers.** Not built. Trigger: boundary timers are built.
- **Webhook escalation.** Escalation is not built, so no escalation event can
  fire a webhook yet. An escalation must fire its webhook when one is configured
  (ADR-0022). Trigger: escalation is built.

## Deferred from the webhook slice (ADR-0093)

- **Signing secret rotation.** Today a signing secret is replaced by deleting
  the webhook and creating it again, with all its settings (ADR-0112). Trigger:
  the first receiver that cannot accept a new secret without downtime. The
  24-hour overlap in `docs/api.md` stays planned until then.
- **Deliveries endpoint.** `GET /webhooks/{name}/deliveries`. Trigger: the first
  integrator who asks for delivery history over the API.
- **Pruning notifications (ADR-0050).** Rows grow without bound. Trigger: the
  outbox passes a size an administrator wants to bound.
- **Retries while the API is down (ADR-0094).** Retries run in the API process,
  so a crashed API delays them. Trigger: a deployment that cannot accept delayed
  sends during an API restart, which would also justify the separate worker
  process (ADR-0093).
- **Strict order across a retry (ADR-0094).** A retried event arrives after
  later events of its run. Trigger: the first receiver that cannot order by
  `seq`. The fix is one job at a time for each run, which holds back later
  events.
- **`NotificationSent` and `NotificationFailed` events (ADR-0050, US-NTF-04).**
  Recording deliveries in the run's log. These events would change the run's
  head sequence from the worker, so they need their own design. Trigger: an
  auditor asks for delivery in the run's log.
- **System webhooks, `/api/v1/system-webhooks` (ADR-0023, ADR-0043).** Trigger:
  the first system event that an integrator needs.
- **Email.** Trigger: a process needs a message that a webhook cannot serve
  (ADR-0023, ADR-0048).
- **A worker process of its own.** Delivery runs in the server process
  (ADR-0093). Trigger: delivery competes with requests for resources, or a
  second server process runs.
- **Rotation job for the secrets ring (ADR-0096).** Re-encrypts webhook secrets
  under the active key, then retires the old key and records it in the system
  log (ADR-0054). Until then, an operator sets each secret that uses a retired
  key again. Trigger: first key rotation of the secrets ring.

## Deferred from the voting design

- **Delegation to a standing deputy.** Actors pre-assign a deputy who may vote
  for them. Proxy voting by the owner covers the immediate need (ADR-0041).
  Trigger: the first time an owner proxies for the same person repeatedly.
- **Message events.** Manual close is an engine command, not a BPMN message, so
  message events stay out of the subset (ADR-0040). Revisit if a process needs
  BPMN-native coordination with an outside system.

- **Auto-advance with a block present.** When a block is cast before quorum,
  does auto-advance still complete at quorum, closing as `veto`, or does the
  round wait for every actor to vote? Currently the former. Trigger: first real
  process with blocking and auto-advance.

- **Human step for unknown service outcomes.** ADR-0042 is an explicit exception
  to the no-administrator rule. Trigger: the first real unknown outcome. Revisit
  if designers want unattended recovery for specific tools, which would need the
  tool to be safe to re-run.

- **Migration of runs already in progress.** Out of scope for now: a running
  process stays on its template (ADR-0014). Revisit when a process must change
  mid-run. Open question to answer then: when a run moves while a round is open,
  does the round carry over unchanged, or close and reopen on the same step with
  prefill?

## Quick pass, closed

- Reassignment and system-level actions were missing from the event model. Now
  covered by `TaskReassigned` and the system log (ADR-0043).

## Resolved while walking stories

- Session revocation endpoint added (ADR-0046), superseding ADR-0008.

## Resolved while walking stories

- The engine knows no UI (ADR-0047). Interface links are out of this spec.

## Interface spec (separate, later)

- How interfaces are reached: the forwarding idea from earlier (`/api/v1/ui/...`
  redirecting to a configured interface) is a candidate for that spec.
- Whether emails carry a link, and how it is built.
- Template editing, the task page and the run page.

## Open with the bundle and template design

- **Deployment pipeline.** `read_bundle` and `parse_bpmn` check the container
  and XML envelope only. Do not feed uploads to SpiffWorkflow or execute them
  based on those checks. Validate extensions, graph references, actors, forms,
  routes, templates and CEL first. Use the checked tree to build the graph.

- **Size caps.** The proposed defaults are in ADR-0048. Confirm them before the
  first deployment.
- **HTML email.** Deferred. If wanted, it is a new ADR covering a Markdown or
  HTML renderer, a sanitiser, a text part for `multipart/alternative`, and
  whether placeholder values are escaped before rendering. Without the last
  point, a value containing markup could change the email's structure.

## Resolved

- Late group joiners do not see open steps. Membership is frozen at activation,
  which keeps quorum fixed (ADR-0017). Confirmed.

- `pw:veto` is not allowed by default (ADR-0040). Confirmed.
- Notification rows are kept and prunable by an administrator at any time
  (ADR-0050).

## Resolved

- Header injection is handled by folding, not refusal (threat model T-17).
- `pw:proxy ownerAsActor` is configurable, default `forbid` (threat model T-04).
- No notification rate limit for now (threat model T-24). Revisit if a flood
  happens.
- Audit against database administrators is not a current priority (threat model
  T-28).

## From the threat model

- Threat model decisions: T-04 (owner as actor), T-24 (notification rate limit),
  T-28 (audit trail against database administrators), T-20 (kickoff opt-in).
- Controls the specs did not yet state: header-injection refusal, no redirects
  on webhook delivery, entity-safe BPMN parsing, request size limits.

## Resolved

- Kickoff, reassignment and visibility are limited to the definition's declared
  actors (ADR-0052).

## PostgreSQL-specific features to watch (ADR-0053)

- `prozesswerk.auth.administration` uses `ON CONFLICT DO NOTHING` and locks
  `group_membership` in `SHARE ROW EXCLUSIVE` mode.
  `prozesswerk.api.administration` serialises retries with a transaction
  advisory lock. The creation retries were reviewed before password changes
  (ADR-0067, ADR-0078).

- `prozesswerk.auth.local` inserts missing counters with
  `ON CONFLICT DO NOTHING` and locks them with `FOR UPDATE`.

- `migrations/env.py` selects the owner role. Migration `0003` grants runtime
  permissions (ADR-0060). Before storing sensitive form data, provision the
  separate `prozesswerk_data` role and test it with a restricted login.

- Enum types for event types, states and outcomes.
- Partial unique indexes on `activation` and `task`.
- `SELECT ... FOR UPDATE` on the run row, for write serialisation.
- `prozesswerk.auth.sessions` relies on PostgreSQL `READ COMMITTED` and row
  locks for refresh rotation. It uses `pg_advisory_xact_lock` to serialise
  provisioning for a provider and subject.
- `prozesswerk.processes.deployment` takes a PostgreSQL advisory lock after
  validation. Revisit serialisation across names if deployment rates warrant it.
- `prozesswerk.api.work` takes a transaction advisory lock for each command key.
  `prozesswerk.processes.execution` uses `FOR UPDATE OF run` and reads task
  state after acquiring the lock under `READ COMMITTED`.
- `prozesswerk.processes.notices` uses `pg_notify` and `LISTEN` with a dedicated
  psycopg connection for change notices (ADR-0072).
- `prozesswerk.db.runs` uses PostgreSQL JSONB and partial unique indexes for
  open activations and live tasks. Migration `0014` locks the run table before
  checking that a downgrade can safely remove it.
- `prozesswerk.db.definitions` uses `UNIQUE NULLS NOT DISTINCT` for start rules
  in migration `0012`. The runtime role can read and insert definition records
  but cannot update or delete them.
- `prozesswerk.api.browser` uses `DELETE ... RETURNING` for login attempts.
- `prozesswerk.auth.device` uses `SELECT ... FOR UPDATE` to serialise polls.
- `prozesswerk.auth.bootstrap` locks membership writes with
  `SHARE ROW EXCLUSIVE` and reads `session_user` for the audit log.
- `prozesswerk.queue.driver` uses psycopg’s raw cursor for PgQueuer SQL.
- `prozesswerk.auth.groups` uses `SELECT ... FOR UPDATE` and
  `ON CONFLICT DO NOTHING` during provider sync.

## Deferred from ADR-0083

- Notify the assigned person when an administrator records a submission for
  them. ADR-0041 expects this for owner proxy votes too. Trigger: notifications
  are built.
- Owner proxy votes (ADR-0041) are still unbuilt. They share the `pw:proxy` gate
  and the reason rules.
- `pw:proxy ownerAsActor` is not read. Administrators are always refused on
  their own task. The owner option comes with ADR-0041.

## Deferred from ADR-0079

- **`first_participant` behind a gateway.** The field needs the start event to
  lead straight to a user task. Trigger: a process needs to choose the actor of
  a first step that follows a gateway.

## Scale triggers

- **Load testing.** Not planned (ADR-0025). Trigger: sustained queue backlog, or
  volume reaching ten times the expected level. Then design a load test and
  decide where it runs.

## Next steps

- **Revocation receipt retention.** Include expired `revocation_receipt` rows in
  the idempotency cleanup job. Expiry already permits key reuse.

- **Account linking.** Before allowing several subjects from one issuer on the
  same account, bind each session to a specific identity. Refresh currently
  rejects any ambiguous match.
- **Loopback fallback (US-AUTH-05).** Decide who owns the redirect. ADR-0011
  registers loopback with Authentik, but the spec has the engine issue a
  one-time code to the CLI. Prefer the fixed provider callback and an engine
  grant bound to a CLI verifier and loopback port. Never send provider tokens or
  an engine session token to the listener.
- **Device cleanup.** Include expired `device_grant` and `login_attempt` rows in
  scheduled cleanup. New starts already remove expired rows of their own kind.
- **OIDC clients.** Verify the chooser in a real browser, including its content
  security policy and local form submission. The HTTP tests check the response
  and API separately.
- **Update sockets.** Each socket holds its own database connection (ADR-0072).
  When open sockets approach the connection limit, share one listener per
  process. A client that vanishes without closing holds its connection until the
  server's ping times out or the token expires.
- **Notice load.** Every socket receives every notice on the channel and checks
  access for each one. Oversight sockets get all of them (ADR-0091). Share one
  listener per process when this load matters.
- **CLI portability.** The credential lock uses POSIX `flock`. Review before
  supporting clients without that facility.

- **Login counter retention.** Before production, prune expired `login_failures`
  rows in the cleanup job. Reuse already resets an expired window.

- **Session expiry.** Before production, schedule deletion of expired sessions
  and their spent digests with a restricted cleanup role. Session deletion also
  deletes provider credentials. If retaining expired sessions, run
  `expire_credentials` at cleanup. Add the key rotation worker and audit key
  retirement before retiring any provider key (ADR-0054).

- **Story baseline.** Remove the temporary baseline once every active story has
  a test (ADR-0059).

- **Checklist limits.** Before production use, add parking for an empty
  downstream actor set. The current command rolls back instead. Before adding
  multiple submissions per step, distinguish their results in the deliverables
  response. Checklist replay compares projections without reading form values.
  Include deployment and command receipts in scheduled cleanup.
- **Form safety.** Before accepting untrusted bundles, bound schema evaluation
  cost, including regular expressions and repeated references. Before exposing
  submissions, set request limits (T-07) and check date and time zone formats
  across the API and UI (ADR-0032).
- **Return after parallel work.** Before implementing reverts, specify which
  branch an actor may return work to after a join (ADR-0038). Before
  implementing explicit termination and escalation, settle the syntax and audit
  events for those outcomes (ADR-0029).
- **Worker fairness.** If long chains of automatic transitions delay other runs,
  measure the delay and evaluate a replenishing per-run budget at committed
  transition boundaries (ADR-0056).
- **CEL safety.** Before accepting uploaded expressions, verify the depth check
  separately from the native iteration limit (ADR-0056, T-16). In 0.1.4,
  `Expression.serialize()` returns a protobuf `Any` with a
  `cel.expr.CheckedExpr`. Decide how to obtain the official descriptors and a
  decoder before traversing that tree. Do not infer depth by counting
  parentheses. Check the wheel on the deployment image.

## Later

- **Translation.** Process labels, email text and any interface text will need
  locales. Not now. The bundle is the place for them (ADR-0051). Then choose the
  text by `user.locale`, which nothing in the engine reads yet (ADR-0118).
- **Engine codes in event names.** Resolved: the API stays in English, including
  event type names (ADR-0051).
- **Voting scenarios for UI test data.** Need a second small bundle with
  `pw:quorum`. The team example has no voting. Ask the owner before writing the
  bundle.
- **Vote in the finance example.** The example's spec step 4 (everyone's
  thumbs-up) is left out. Quorum and `pw:quorum` are not built (ADR-0040).
  Trigger: voting is built. The vote then uses `count`, and the example README
  lists it.
- **Link checks (ADR-0082).** The https, user information and host checks are
  not implemented, and `format: "uri"` is not enforced. Trigger: the first
  process that stores links. The finance example guards its URL with a schema
  `pattern` until then.
- **Several bundles for human UI testing.** Load more than one process
  definition so people can click through different processes. Not a priority. No
  design yet.

## Bridges we will cross later

- **Process editor.** Built in Werkbank (ADR-0033, ADR-0107, ADR-0108). Open:
  - US-DIS-03 stays pending. It needs errors for unrouted outcomes, and the
    engine has no outcomes yet. Trigger: conditional routing (ADR-0029).
  - Forms are edited as JSON Schema text. Trigger: a designer who cannot write
    JSON Schema.
  - Renaming a participant does not change the steps that name it. Validation
    reports them one at a time.
- **Lower-level data model decisions.** Exact table definitions are part of the
  data model spec, not yet written.

## Files in submissions (superseded)

ADR-0082 replaces file storage with links to external documents. Submitted files
are out of scope. Revisit only if a real need appears, and then start from
ADR-0081 and commit `9416357`. The commit was on branch `docs/attachments-adr`,
which is no longer local.

## Open: guest assignments (ADR-0065)

[ADR-0065](decisions/0065-guest-assignments.md) records the accepted design.
Implementation is pending. Before implementation, decide:

- Who may name a guest, supply or correct the delivery address, resend an
  invitation and revoke access? Where does the address come from, who can see it
  and how long is it kept?
- How long do invitations and sessions last? How does a guest recover after a
  lost link or expired session? What happens to earlier invitations and sessions
  on reissue?
- What rate limits apply to exchanges, failed attempts, task reads and
  submissions?
- How does the interface select the guest session when an account session is
  also present? Specify cookie and origin rules with ADR-0064 in view.
- How does the API report guest status and expiry, and distinguish expired or
  used invitations, reassignment, a closed activation and a step that is no
  longer waiting without exposing other assignments?

Cover the task read and submission contract, guest actor records, audit events
and stable story IDs in the specifications and tests. Test forwarded links,
scanner visits, concurrent exchanges, secret leakage in logs and loss of access
on the next request.

## Parked: local helper for individual users (ADR-0063 reserved)

- **What.** A local process for one user, bound to `127.0.0.1`, Linux first. It
  serves the browser client build, signs the user in with the device flow, keeps
  the engine refresh token in a 0600 file, and forwards an explicit allow-list
  of API routes with a bearer token. The browser never holds an engine token.
- **Why.** A client on a different site cannot rely on the same-site session
  cookies used by the hosted client.
- **Recommendation.** An opt-in second deployment mode, built in this
  repository, reusing the CLI's token and lock code, adding no runtime
  dependency.
- **Priority.** The hosted client comes first (ADR-0064). Decide on the helper
  before writing code.
- **Triggers to revisit.** A user needs the client without a sibling host. A
  deployment cannot meet the same-site cookie rule. Or device login is opened to
  non-CLI clients.
- **Open before starting.** Whether sessions record their client kind (`cli` or
  `helper`). Whether the helper's start page lives in the helper or in the
  engine's chooser. The local request controls and their tests.
