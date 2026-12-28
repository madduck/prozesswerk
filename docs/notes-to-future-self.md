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

## Deferred on purpose

- **Paths by form values (US-RUN-07).** Such as a second signature above an
  amount. The engine cannot read stored values (ADR-0024). One way is to
  evaluate each condition when the form is submitted, and to record only the
  result. Voting and escalation are built, so this is the next large gap. It
  needs its own design first.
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
- **CEL option A: wire the library into the engine.** `cel-expr-python` is a
  dependency, but only probes use it. Add `protobuf` and verify the depth check
  (ADR-0056). The rules for votes and work are built in and checked at deploy.
  Trigger: a designer needs a custom expression.
- **Voting-based rejection.** Not in this version (ADR-0018).
- **Retry budgets for people.** A path without approval can lead back as often
  as people take it (ADR-0127). Only escalation has a limit: each strategy
  applies once in a run (ADR-0131). Trigger: a process needs a limit on how
  often work goes back.
- **Other notification channels.** Email and webhooks only (ADR-0023). Trigger:
  a channel is needed that a webhook cannot serve.
- **Horizontal scaling.** Single worker (ADR-0025). Trigger: sustained queue
  backlog or the availability target being missed.

## Deferred from escalation (ADR-0131, ADR-0132)

- **More strategies (ADR-0131).** Reminders, adding people, and escalating by
  hand are not built. Trigger: a process that needs one.
- **Extending a due date.** Nobody can move the due date of an open step.
  Sending the run back does not help, because the step keeps its date. Trigger:
  the first person who needs more time.
- **Live test of a vote that runs out.** The engine tests cover it with an
  injected clock. Werkbank has a live test for handing a step over, but none for
  a vote. Trigger: a fault that only shows in a running server.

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
  round wait for every actor to vote? Currently the former (ADR-0127). Trigger:
  first real process with blocking and auto-advance.

- **Human step for unknown service outcomes.** ADR-0042 is an explicit exception
  to the no-administrator rule. Trigger: the first real unknown outcome. Revisit
  if designers want unattended recovery for specific tools, which would need the
  tool to be safe to re-run.

- **Migration of runs already in progress.** Out of scope for now: a running
  process stays on its template (ADR-0014). Revisit when a process must change
  mid-run. Open question to answer then: when a run moves while a round is open,
  does the round carry over unchanged, or close and reopen on the same step with
  prefill?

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
- `prozesswerk.processes.escalation` sets `statement_timeout` for each step, and
  `prozesswerk.processes.execution` skips runs that are locked (`SKIP LOCKED`)
  when it escalates (ADR-0131).
- `prozesswerk.db.runs` uses PostgreSQL JSONB, partial indexes for open
  activations, live tasks and due dates, and an array with a GIN index for the
  people who may close a vote. Migration `0014` locks the run table before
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
  downstream actor set. The current command rolls back instead. If an overdue
  step cannot end for that reason, it stays open and takes no answers, and only
  the log says so (ADR-0131). Before adding multiple submissions per step,
  distinguish their results in the deliverables response. Checklist replay
  compares projections without reading form values. Include deployment and
  command receipts in scheduled cleanup.
- **Form safety.** Before accepting untrusted bundles, bound schema evaluation
  cost, including regular expressions and repeated references. Before exposing
  submissions, set request limits (T-07) and check date and time zone formats
  across the API and UI (ADR-0032).
- **Ending or escalating by hand.** People cannot do either from a task. Before
  implementing `terminate` and `escalate`, settle the syntax and audit events
  for those outcomes (ADR-0029). Escalation by a due date is separate and built
  (ADR-0131).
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
- **Several bundles for human UI testing.** `scripts.db` loads only the team
  sign-off. The other folders in `examples/` show votes, blocks, due dates and
  escalation, but someone has to deploy them. Not a priority.

## Bridges we will cross later

- **Process editor.** Built in Werkbank (ADR-0033, ADR-0107, ADR-0108). Open:
  - US-DIS-03 stays pending in the engine. Unrouted outcomes are refused, and
    Werkbank shows them on the diagram (ADR-0127). What is missing is a test
    here that carries the story marker.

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
