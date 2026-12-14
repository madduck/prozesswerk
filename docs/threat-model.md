# Threat model

Status: draft. Derived from the specs as they stand. Each threat has a control and a
test. Where a threat needs a decision, it is listed under Decisions needed.

## Scope and assumptions

- The engine runs on a server we control. The database is reachable only from the
  engine and its worker. Administrators of the database are trusted, but their
  actions are not invisible (see T-22).
- Clients are untrusted: browsers, the CLI, designers' uploads, integrators' webhook
  receivers, and the external services that service tasks call.
- Designers are trusted to write processes, but not trusted to reach beyond the
  engine's configured boundaries. A designer can write a bad process; the
  deployer's bindings and the engine's limits contain it.

## Trust boundaries

1. Internet to the API (authentication, authorisation, input validation).
2. Designer to the deploy path (bundle upload, BPMN parsing, expression checking).
3. Engine to external endpoints (webhooks, email relay, service tools).
4. External endpoints to the engine (webhook receivers, service results).
5. Engine to the database and to the secret store.

## Threats

### Access to tasks and votes

**T-01. A leaked task id gives access.** A task id appears in email and in the
interface. *Control:* ids are random UUIDs, and every request checks the caller is
the task's actor (ADR-0019). *Test:* a non-actor gets `404`, not `403`, so the
response does not confirm the task exists.

**T-02. Enumeration of task ids.** *Control:* random UUIDs are not guessable, and
failures are uniform (T-01). *Test:* sequential ids are never issued.

**T-03. Forged vote.** A caller submits a vote as someone else. *Control:* the vote's
actor is the authenticated caller or, for a proxy, the owner recorded against a reason
(ADR-0041). *Test:* a vote for another actor's task without the proxy right is refused.

**T-04. Owner completes their own task.** The process owner is also an actor of the
step, and uses proxy to complete it, which removes the separation between proposer and
decider. *Control:* per step, `pw:proxy ownerAsActor` is `forbid` by default, so a
proxy for the owner's own task is refused. A simple lock-step process can set `allow`.
*Test:* the default refuses; `allow` permits.

**T-05. Proxy abuse.** An owner records phone-in votes that did not happen. *Control:*
each proxy vote records owner, actor, reason and time; the actor is notified (ADR-0041).
The reason is required. *Test:* proxy without a reason is refused; the notification is
sent. This is detection, not prevention: an owner who lies is caught by the actor's
notification and the record.

**T-06. Double submission.** A retry records two votes. *Control:* one vote per actor
per activation, enforced by a unique index (data model). Idempotency keys return the
original response (ADR-0045). *Test:* a repeated key returns the first result.

**T-07. Denial by large submissions.** A form with huge data exhausts storage.
*Control:* request body size limit, and a schema limit on string and array sizes.
*Test:* an oversized body is refused before parsing.

### Authentication and sessions

**T-08. Credential stuffing on local accounts.** *Control:* rate limits per username and
per IP, and identical responses for unknown users and wrong passwords (ADR-0004).
*Test:* repeated failures are limited.

**T-09. Stolen access token.** *Control:* 5-minute lifetime; revocation at refresh;
administrator revocation (ADR-0046). *Test:* a revoked session cannot refresh.

**T-10. Refresh token reuse.** *Control:* rotation, with reuse revoking the session
(ADR-0006). *Test:* the reuse test in `auth.md`.

**T-11. Cross-site request on a state change.** *Control:* the custom header, and
`SameSite=Lax` cookies (ADR-0045, ADR-0019). *Test:* a POST without the header is
refused.

**T-12. Cross-site WebSocket hijack.** *Control:* `Origin` allow-list on cookie-authenticated
upgrades (ADR-0019). *Test:* a disallowed origin is refused.

**T-13. Token in a URL.** *Control:* tokens never in query strings. *Test:* the
request logger does not record `Authorization` headers.

**T-14. Compromised CLI credential.** *Control:* the refresh token file is readable
only by its owner, and holds no identity provider token (ADR-0011). *Test:* file mode
is checked at write.

### Process definitions and deployment

**T-15. Hostile BPMN file.** A bundle triggers XML entity expansion or external
entity loading when parsed. *Control:* parse with entity resolution off and no
network access; size limit on the bundle (ADR-0048). *Test:* a billion-laughs document
and an external entity reference are refused, without a memory spike.

**T-16. Expression cost.** A CEL condition or quorum expression is expensive to
evaluate. *Control:* CEL is not Turing-complete, and expressions are checked at deploy.
*Test:* a deeply nested expression is refused above a configured depth.

**T-17. Header injection in email.** A placeholder value contains a line break and
forges a header, such as a hidden copy. *Control:* carriage returns and line feeds in
header values are folded: each becomes CRLF followed by whitespace, as RFC 5322 allows
for folding. A line break can then only continue the header, never start a new one.
*Test:* a value containing `
Bcc:` produces one header, with no new `Bcc` line.

**T-18. Designer routes webhooks to an attacker.** A designer declares a webhook whose
URL is an attacker's endpoint. *Control:* declarations contain no URLs; only a
deployer's binding does (ADR-0049). *Test:* a bundle containing a URL is refused.

**T-19. Designer escalates through start rules.** *Control:* only `Designers` may deploy
(ADR-0035), and start rules are fixed per version. *Test:* a non-designer cannot deploy.

**T-20. Starter routes work to someone who should not act.** *Control:* a process can
involve only its declared actors (ADR-0052). A kickoff chooses only from them, and
reassignment cannot add anyone else. *Test:* a kickoff naming an undeclared person is
refused, and a reassignment outside the declared set is refused.

### Outbound calls

**T-21. Server-side request forgery.** A webhook URL points at an internal address,
or resolves to one after the check. *Control:* the private-address rule, applied after
DNS resolution, and again at delivery (ADR-0023). Redirects are not followed.
Connections are made to the address that was checked. *Test:* a URL resolving to a
loopback, link-local or private address is refused, including on redirect and on a
second lookup that changes its answer.

**T-22. Webhook receiver replays old messages.** *Control:* Standard Webhooks
timestamp, with a five-minute tolerance, and the event id for de-duplication
(ADR-0023). *Test:* an old timestamp is refused.

**T-23. Webhook secret leaks at rest.** *Control:* secrets and bearer tokens encrypted
at rest, with the key held outside the database (ADR-0049). *Test:* the database holds
ciphertext only; the API never returns a secret after creation.

**T-24. Notification flood.** A process sends many emails to one person. *Control:*
none for now. Accepted by decision: notification volume is low, and one template per
event is hard to rate-limit. Revisit if a flood happens.

### Data and audit

**T-25. Form data in an email or webhook.** *Control:* form values are never declared
for templates and never in payloads (ADR-0024, ADR-0048). *Test:* a template that names
a form field is refused at deploy.

**T-26. Redacted data recovered from notifications.** *Control:* notifications store
no content (ADR-0023). *Test:* notification rows contain no body field.

**T-27. Audit trail altered by an application user.** *Control:* the application role
has no update or delete on events, system log or data records, except redaction
(ADR-0031, ADR-0024). *Test:* the role's grants are checked in a migration test.

**T-28. Audit trail altered by a database administrator.** Accepted for now. Hash
chaining is deferred (US-AUD-04). Mitigation: off-host backups of the event log.

**T-29. Evidence removed by pruning.** Queue pruning or notification pruning removes
records. *Control:* pruning is administrator-only, a dry run unless confirmed, and
recorded in the system log (ADR-0043, ADR-0050). *Test:* each prune writes a system event.

**T-30. Secrets in logs.** *Control:* logs never include secrets, tokens or form values.
*Test:* a log scan in the test suite finds no known secret.

### Operations and supply chain

**T-31. Vulnerable dependency.** *Control:* dependencies are approved (`AGENTS.md`),
and pinned by the lock file. SpiffWorkflow and lxml are high-impact. *Test:* a
dependency audit runs in the validation suite.

**T-32. Unsafe reverts.** A revert repeats an external effect. *Control:* reverts
refuse to pass `pw:reversible="false"` tasks (ADR-0039). *Test:* the refusal names the task.

**T-33. Queue job tampering.** A job carries stale or forged data. *Control:* jobs
carry ids only, and re-read state on execution (data model, queue section). *Test:* a job
for a closed activation does nothing.

## Decisions

1. **T-04.** Decided: configurable per step, `forbid` by default.
2. **T-24.** Decided: no notification rate limit for now.
3. **T-28.** Deferred: audit against database administrators is not a current priority.
4. **T-20.** Decided: the set of possible actors is declared by the definition (ADR-0052).

## Gaps this draft found

- **Email header injection** (T-17) and **redirect-following in webhook delivery**
  (T-21) were not in the specs. They are now stated as controls.
- **Parsing hostile XML** (T-15) was not in the specs. The BPMN parser must be set to
  refuse entities.
- **Request size limits** (T-07) were not specified.
