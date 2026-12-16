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

- **Form data retention and erasure.** Deferred by decision. The data table is
  separate from events so this can be added later (ADR-0024). Trigger: first
  real personal data in production, or a compliance request.
- **Replay after redaction.** Not supported. Replay is a debugging tool
  (ADR-0013). Revisit only if an audit requirement needs replay of redacted
  runs.
- **Business-hours deadlines.** Not supported (ADR-0028). Trigger: a process
  that must not run its clock outside working hours.
- **Hash-chain tamper evidence.** Not in this version (US-AUD-04). Trigger: an
  auditor asks for verifiable immutability. Trigger: the first time an
  administrator needs to revoke a session in a hurry.
- **Asymmetric engine tokens.** HS256 for now (ADR-0007). Trigger: another
  service must verify engine tokens.
- **Multi-tenancy.** One engine per organisation (ADR-0034). Trigger: the number
  of organisations makes separate deployments unmanageable.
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

## Resolved while walking stories

- Deployment group is `Designers` (ADR-0035).
- A first step always has an actor, so a first step never parks (ADR-0036).

## Resolved while walking stories

- Reopening completed runs is allowed (ADR-0038).
- The starter may revert the immediately preceding step in either capacity
  (ADR-0038).
- Service tasks that cannot be repeated are marked `pw:reversible="false"`, and
  reverts past them are refused (ADR-0039).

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
- **WebSocket updates.** Use `app.state.authentication.socket` as the FastAPI
  dependency on update routes. Define subscriptions and message permissions with
  the first live run view. Only the test route exercises upgrades so far.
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
  downstream actor set. The current command rolls back instead. Finish the
  separate authorised reader for form values. Decide who may read each
  submission and when before granting access. Checklist replay compares
  projections without reading form values. Include deployment and command
  receipts in scheduled cleanup.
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
  locales. Not now. The bundle is the place for them (ADR-0051).
- **Engine codes in event names.** Resolved: the API stays in English, including
  event type names (ADR-0051).

## Bridges we will cross later

- **Designer modeler with bpmn-js.** Accepted in principle (ADR-0033). It is a
  frontend dependency, so it needs approval under AGENTS.md when we get to it.
  Trigger: the start of UI work.
- **Lower-level data model decisions.** Exact table definitions are part of the
  data model spec, not yet written.

## Open: guest step completion (no account, one step) — problem recorded 2026-12-16

Status: no decision yet. No code or route may be built for this until an ADR is
accepted. The ADR number is 0065, reserved for it. This entry records the
problem and the decisions it needs, so the work is not rediscovered from the UI
side.

**The problem.** Some steps need someone with no Prozesswerk account, such as an
external reviewer, supplier or contractor. They should open a link from an
email, complete the step, and leave. This is not possible today, for these
reasons:

- **Access requires login.** ADR-0019 says a task URL carries a random id, not a
  token, and following it requires login. Access is checked on each request
  against the current activation's actors.
- **Links carry no credential.** ADR-0019 rejects links that grant access,
  because links are forwarded and leak. A leaked link should give only a login
  prompt.
- **The engine builds no UI links.** ADR-0047 withdrew forwarding. Emails carry
  no interface link until an interface spec decides.
- **No guest identity exists.** Identities are keyed on `(provider, subject)`
  (ADR-0002), and identities are never linked by email. Nothing represents a
  person who acts on one step and has no account.

Adding a credential type and an identity changes the security model. That needs
an ADR, a threat-model section, and changes to `docs/auth.md` and `docs/api.md`.

**What an interface needs from the engine.**

1. **Entry.** An email link lands the person on the step without a login prompt.
   A URL fragment is never sent to a server, so the credential must travel in
   the first request's path or query. The engine then redirects to the interface
   with the credential moved to the fragment. The access-log copy of that first
   request must be accepted or scrubbed.
2. **No consumption on GET.** Email scanners and link previewers follow links. A
   single-use credential must not be consumed by a GET. Consumption happens in
   an explicit POST.
3. **Authentication after entry.** Preferred: the interface posts the credential
   once, and the engine sets a short-lived `HttpOnly` cookie scoped to that one
   activation. Alternative: a per-request header, which keeps the credential in
   every request.
4. **The same task contract.** `GET /tasks/{id}` and
   `POST /tasks/{id}/submissions` work unchanged for a guest. The guest session
   also reports that it is a guest session, its expiry, and distinct errors for:
   expired credential, used credential, not an actor (reassigned), activation
   closed, and step no longer waiting. A generic 401 is not enough.
5. **Scope.** A guest reaches one task only. No dashboard, run list, other
   tasks, event history or notifications. Any other task id returns 404, not
   403, so the endpoint cannot be used to probe.
6. **Lifetime.** The credential ends when the activation closes, the actor is
   removed by reassignment (ADR-0043), the run is reverted past the step
   (ADR-0038), or an administrator revokes it. Reassignment takes effect on the
   next request, as ADR-0019 already requires.
7. **Identity and audit.** A guest needs its own actor record, never merged with
   an account that has the same email address. Events record the guest as the
   actor.
8. **Front-end constraints.** The guest page makes no third-party requests, and
   sends `Referrer-Policy: no-referrer`. The form is rendered from the same JSON
   Schema as for logged-in actors, with text from the process bundle (ADR-0051).

**Decisions needed.**

1. Credential form: an opaque random value of at least 256 bits, stored only as
   a SHA-256 hash, as engine refresh tokens are.
2. Single use, time limited, or both (consumed on first exchange, expiring too).
3. The first-hop redirect shape, and whether its access-log exposure is
   accepted.
4. Exchange (recommended) or per-request header.
5. Which steps may have guests: any step, or only steps a designer marks.
   Whether a group assignment may include guests, or only a named person.
6. How an email address becomes a guest assignment, given that the engine must
   not link identities by email. Whether the process names the address and the
   engine stores it.
7. Rate limits on exchange, on task reads, and on failed credential
   presentations.
8. Spec changes: the ADR, a `docs/auth.md` section, `docs/api.md` routes,
   threat-model entries for credential leakage, scanner consumption and log
   exposure, and new user stories with stable IDs.

**Interaction with ADR-0064 (sibling origins).** If the interface is on a
sibling host, the guest's exchange call is cross-origin and must pass the same
CORS rules. Decide the guest design with ADR-0064 in view.

**Suggested order.** Write the ADR and the `docs/auth.md` section before any
code. Then the routes and the exchange. The interface side follows.

## Parked: local helper for individual users (2026-12-16)

- **What.** A local process for one user, bound to `127.0.0.1`, Linux first. It
  serves the browser client build, signs the user in with the device flow, keeps
  the engine refresh token in a 0600 file, and forwards an explicit allow-list of
  API routes with a bearer token. The browser never holds an engine token.
- **Why.** A browser client on another origin cannot use cookie sessions without
  the cross-origin cookie change in ADR-0064. Browsers block or partition those
  cookies.
- **Recommendation.** An opt-in second deployment mode, built in this repository,
  reusing the CLI's token and lock code, adding no runtime dependency.
- **Parked because.** The hosted client comes first (ADR-0064, proposed). The
  helper needs its own ADR before code. The number is 0063, reserved for it.
  Confirm the number when work resumes.
- **Triggers to revisit.** A user needs the client without a sibling host. A
  deployment cannot meet the same-site cookie rule. Or device login is opened to
  non-CLI clients.
- **Open before starting.** Whether sessions record their client kind (`cli` or
  `helper`). Whether the helper's start page lives in the helper or in the
  engine's chooser. The local request controls and their tests.

## Open with ADR-0064 (sibling origins)

- **Cookie names.** `pw-access` and `pw-refresh` are proposals. Confirm before the
  first sibling release.
- **Session binding.** Could a claim or echoed value bind the session to the
  browser origin, so cookie injection alone is not enough (T-34)? A new mechanism,
  needing its own decision.
- **Localhost origins.** Allow `http://localhost:<port>` in a development
  configuration only. Confirm.
- **Operations.** Where the allow-list and cookie domain are configured, and the
  proxy in front of the engine (`docs/operations.md`).
