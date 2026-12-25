# Threat model

Status: draft. Derived from the specs as they stand. Each threat has a control
and a test. A control marked (planned) is not in the code yet, and its test does
not exist yet. Where a threat needs a decision, it is listed under Decisions
needed.

## Scope and assumptions

- The engine runs on a server we control. The database is reachable only from
  the engine and its worker. Administrators of the database are trusted, but
  their actions are not invisible (see T-28).
- Clients are untrusted: browsers, the CLI, designers' uploads, integrators'
  webhook receivers, and the external services that service tasks call.
- Designers are trusted to write processes, but not trusted to reach beyond the
  engine's configured boundaries. A designer can write a bad process; the
  engine's limits and the system log contain it.

## Trust boundaries

1. Internet to the API (authentication, authorisation, input validation).
2. Designer to the deploy path (bundle upload, BPMN parsing, expression
   checking).
3. Engine to external endpoints (webhooks, email relay, service tools).
4. External endpoints to the engine (webhook receivers, service results).
5. Engine to the database and to the secret store.

## Threats

### Access to tasks and submissions

**T-01. A leaked task id gives access.** A task id appears in email and in the
interface. _Control:_ ids are random UUIDs, and every request checks the caller
is the task's actor (ADR-0019). _Test:_ a non-actor gets `404`, not `403`, so
the response does not confirm the task exists.

**T-02. Enumeration of task ids.** _Control:_ random UUIDs are not guessable,
and failures are uniform (T-01). _Test:_ sequential ids are never issued.

**T-03. Forged submission.** A caller submits work as someone else. _Control:_
The authenticated caller must be the assigned actor. For an explicitly allowed
proxy vote, record both the owner and the actor, with a reason (ADR-0041).
_Test:_ Refuse another person’s deliverable and an unauthorised proxy vote.

**T-04. Owner completes their own task.** The process owner is also an actor of
the step, and uses proxy to complete it, which removes the separation between
proposer and decider. _Control:_ per step, `pw:proxy ownerAsActor` is `forbid`
by default, so a proxy for the owner's own task is refused. A simple lock-step
process can set `allow`. _Test:_ the default refuses; `allow` permits.

**T-05. Proxy abuse.** An owner records phone-in votes that did not happen.
_Control:_ each proxy vote records owner, actor, reason and time; the actor is
notified (ADR-0041). The reason is required. _Test:_ proxy without a reason is
refused; the notification is sent. This is detection, not prevention: an owner
who lies is caught by the actor's notification and the record.

**T-06. Double submission.** A retry records two submissions. _Control:_ one
submission per actor per activation, enforced by a unique index (data model).
Idempotency keys return the original response (ADR-0045). _Test:_ a repeated key
returns the first result.

**T-07. Denial by large submissions.** A form with huge data exhausts storage.
_Control:_ request body size limit, and a schema limit on string and array
sizes. _Test:_ an oversized body is refused before parsing.

**T-40. Administrator completes work as someone else.** An administrator records
a submission that the assigned person did not make. _Control:_ the step must
declare `pw:proxy`, the caller must be an active administrator, the reason is
required, and the event names both the administrator and the assigned person. No
token or credential of the assigned person is issued (ADR-0083). _Test:_ a proxy
on an undeclared step is refused, a non-administrator is refused, and a recorded
proxy names both people (`test_proxy_submissions.py`).

**T-41. Submitted link runs a script or hides its target.** An actor submits a
`javascript:` URL, or one whose user name looks like a trusted host. _Control:_
a link field accepts only `https` with a host and without credentials, and only
values that pass are reported as links (ADR-0082). The interface shows the host.
An `https` link can still lead to a phishing page. _Test:_ each refused form of
link gives a field error (`test_forms.py`).

### Authentication and sessions

**T-08. Credential stuffing on local accounts.** _Control:_ rate limits per
username and per IP, and identical responses for unknown users and wrong
passwords (ADR-0004). A password change that checks the current password uses
the same limits (ADR-0078). _Test:_ repeated failures are limited.

**T-09. Stolen access token.** _Control:_ 5-minute lifetime; revocation at
refresh; administrator revocation (ADR-0046). _Test:_ a revoked session cannot
refresh.

**T-10. Refresh token reuse.** _Control:_ rotation, with reuse revoking the
session (ADR-0006). _Test:_ `test_t10_reuse_after_multiple_rotations` in
`tests/integration/test_sessions.py`.

**T-11. Cross-site request on a state change.** _Control:_ the custom header,
and `SameSite=Lax` cookies (ADR-0045, ADR-0019). _Test:_ a POST and a PATCH
without the header are refused.

**T-12. Cross-site WebSocket hijack.** _Control:_ `Origin` allow-list on
cookie-authenticated upgrades (ADR-0019), with HTTP only for listed `localhost`
origins while `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is on (ADR-0089, ADR-0095).
_Test:_ a disallowed origin is refused, including `127.0.0.1` and an unlisted
port on `localhost`. _Residual:_ any local process that serves a listed
`localhost` port receives the user’s credentials. Change notices go only to
people who take part in the run, people declared for a step still ahead, or
auditors and administrators, checked for each notice (ADR-0072, ADR-0091,
ADR-0106). _Test:_ an outsider gets no notice for another person’s run; an
auditor and an administrator get notices for every run.

**T-13. Token in a URL.** _Control:_ tokens never in query strings. _Test:_ the
request logger does not record `Authorization` headers.

**T-14. Compromised CLI credential.** _Control:_ the refresh token file is
readable only by its owner, and holds no identity provider token (ADR-0011).
_Test:_ the saved token file has mode 0600. The CLI refuses a file with another
mode or owner on its next use.

### Process definitions and deployment

**T-15. Hostile BPMN file.** A bundle triggers XML entity expansion or external
entity loading when parsed. _Control:_ parse with entity resolution off and no
network access; size limit on the bundle (ADR-0048). _Test:_ a billion-laughs
document and an external entity reference are refused, without a memory spike.

**T-16. Expression cost (planned).** A CEL condition or quorum expression is
expensive to evaluate. _Control:_ CEL is not Turing-complete, and expressions
are checked at deploy. _Test:_ a deeply nested expression is refused above a
configured depth.

**T-17. Header injection in email.** A placeholder value contains a line break
and forges a header, such as a hidden copy. _Control:_ carriage returns and line
feeds in header values are folded: each becomes CRLF followed by whitespace, as
RFC 5322 allows for folding. A line break can then only continue the header,
never start a new one. _Test:_ a value containing ` Bcc:` produces one header,
with no new `Bcc` line.

**T-18. Designer routes webhooks to an attacker.** A designer points a webhook
at an attacker's endpoint, or moves an existing webhook there. _Control:_
designers are trusted to choose where run events go (ADR-0112). The system log
records who changed a webhook and its old and new host. Stored secrets do not
follow a webhook to another host or port. Bundles contain no URLs. _Test:_
`test_t18_secrets_do_not_follow_a_webhook_to_another_origin`,
`test_changes_are_audited_without_secrets_or_full_urls`, and a bundle containing
a URL is refused. _Residual:_ a designer can send run events of any definition
to any public address. The events hold user IDs, run names and free-text
reasons, but no form values. A restriction to one definition prevents mistakes
only, because any designer can remove it.

**T-19. Designer escalates through start rules.** _Control:_ only `Designers`
and `Administrators` may deploy (ADR-0035), and start rules are fixed per
version. _Test:_ anyone else, and a deactivated designer, cannot deploy.

**T-20. Starter routes work to someone who should not act.** _Control:_ a
process can involve only its declared participants (ADR-0052). A kickoff chooses
only from them and their active members (ADR-0110), and reassignment cannot add
anyone else. _Test:_ a kickoff naming an undeclared person or an inactive member
is refused, and a reassignment outside the declared set is refused.

### Outbound calls

**T-21. Server-side request forgery.** A webhook URL points at an internal
address, or resolves to one after the check. _Control:_ the private-address
rule, applied after DNS resolution when a webhook is saved and again at delivery
(ADR-0023, ADR-0093). Loopback is allowed only while the development flag is on
(ADR-0095). Redirects are not followed. Connections are made to the address that
was checked. _Test:_ `tests/unit/test_webhook_targets.py` and
`tests/integration/test_webhook_delivery.py`. They refuse loopback without the
flag, refuse link-local and private addresses with or without it, and refuse a
changed answer at delivery. A redirect is refused, not followed
(`test_redirect_is_not_followed`). _Residual:_ with the flag on, a designer or
administrator can aim a webhook at a service on the same machine.

**T-22. Webhook receiver replays old messages (planned).** _Control:_ Standard
Webhooks timestamp, with a five-minute tolerance, and the event id for
de-duplication (ADR-0023). _Test:_ an old timestamp is refused.

**T-23. Webhook secret leaks at rest.** _Control:_ signing secrets, bearer
tokens and secret headers and query parameters are encrypted at rest, under a
key held outside the database (ADR-0054, ADR-0096, ADR-0112). The server does
not log the URLs of deliveries, because they can contain secret parameters.
_Test:_ the database holds ciphertext only, and the API never returns a secret
after creation (`tests/integration/test_webhook_registry.py`). _Residual:_ a
token that someone puts in the URL itself is stored as text and shown to every
designer.

**T-24. Notification flood.** A process sends many emails to one person.
_Control:_ none for now. Accepted by decision: notification volume is low, and
one template per event is hard to rate-limit. Revisit if a flood happens.

### Data and audit

**T-25. Form data in an email or webhook.** _Control:_ form values are never
declared for templates and never in payloads (ADR-0024, ADR-0048). _Test:_ a
template that names a form field is refused at deploy.

**T-26. Redacted data recovered from notifications.** _Control:_ notifications
store no content (ADR-0023). _Test:_ notification rows contain no body field.

**T-27. Audit trail altered by an application user.** _Control:_ the application
role has no update or delete on events, system log or data records, except
redaction (ADR-0031, ADR-0024). _Test:_
`test_t27_application_cannot_rewrite_history` in
`tests/integration/test_permissions.py` checks that the runtime login cannot
update, delete or truncate `system_event`, `event` or `data_record`.

**T-28. Audit trail altered by a database administrator.** Accepted for now.
Hash chaining is deferred (US-AUD-04). Mitigation: off-host backups of the event
log.

**T-29. Evidence removed by pruning (planned).** Queue pruning or notification
pruning removes records. _Control:_ pruning is administrator-only, a dry run
unless confirmed, and recorded in the system log (ADR-0043, ADR-0050). _Test:_
each prune writes a system event.

**T-30. Secrets in logs.** _Control:_ logs never include secrets, tokens or form
values. _Test:_ a log scan in the test suite finds no known secret.

### Operations and supply chain

**T-31. Vulnerable dependency.** _Control:_ dependencies are approved
(`AGENTS.md`), and pinned by the lock file. SpiffWorkflow and lxml are
high-impact. _Test:_ a dependency audit runs in the validation suite.

**T-32. Unsafe reverts.** A revert discards the work of others, or repeats an
external effect. _Control:_ each right to send a run back is checked, the person
and the reason are recorded, nothing is deleted, and the latest revert can be
undone (ADR-0124). _Test:_ `test_reverts.py`. Planned, with service tasks:
reverts refuse to pass `pw:reversible="false"` tasks (ADR-0039). _Test:_ the
refusal names the task.

**T-33. Queue job tampering.** A job carries stale or forged data. _Control:_
jobs carry ids only, and re-read state on execution (data model, queue section).
_Test:_ a job for a closed activation does nothing.

**T-34. Cookie injection from a sibling host.** _Control:_ browsers reject
`__Host-` cookies with a `Domain` attribute. A sibling cannot set the engine’s
cookies (ADR-0064). _Test:_ access and refresh cookies retain the prefix, use
`Secure` and `Path=/`, and omit `Domain`.

**T-35. Subdomain takeover.** _Control:_ remove an origin before giving up the
host. _Test:_ an unlisted sibling gets no CORS headers on preflight or API
responses. A POST without the custom header fails even from a listed origin.
_Residual:_ an attacker who controls a listed browser origin can read responses
and act as the user.

**T-36. CORS misconfiguration.** Reflecting arbitrary origins, accepting `null`,
or matching by suffix lets other origins read responses. _Control:_ exact-match
comparison; a startup check rejects wildcard and suffix entries (ADR-0064).
_Test:_ `null`, suffix and unlisted-subdomain origins receive no CORS headers.

**T-37. Open redirect through `return_to` or `failure_to`.** _Control:_ exact
origin match on the browser allow-list; HTTPS only for absolute URLs; path
checks unchanged (ADR-0064, ADR-0122). Text from the provider never reaches the
address. _Test:_ `//evil`, userinfo, backslash and suffix forms are refused.

**T-38. Forwarded or replayed guest invitation (planned).** Possession can
transfer to another person. Do not treat it as verified identity. Restrict it to
the original assignment. Test concurrent exchanges, expiry, revocation,
reassignment and a request for a different task (ADR-0065).

**T-39. Invitation leakage or automatic consumption (planned).** Put the
invitation in the UI fragment only. Clear it immediately. Exclude third-party
scripts, analytics and requests. Test that logs omit credentials and that a link
preview or GET cannot redeem an invitation. Require user action before POST.

## Decisions

1. **T-04.** Decided: configurable per step, `forbid` by default.
2. **T-24.** Decided: no notification rate limit for now.
3. **T-28.** Deferred: audit against database administrators is not a current
   priority.
4. **T-20.** Decided: the set of possible actors is declared by the definition
   (ADR-0052).

## Gaps this draft found

- **Email header injection** (T-17) and **redirect-following in webhook
  delivery** (T-21) were not in the specs. They are now stated as controls.
- **Parsing hostile XML** (T-15) was not in the specs. The BPMN parser must be
  set to refuse entities.
- **Request size limits** (T-07) were not specified.
