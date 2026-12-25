# ADR-0112: Shared webhooks and step filters

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`,
  `docs/operations.md`, `docs/threat-model.md`, `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

A binding belongs to one process and one webhook name (ADR-0049, ADR-0093). If
several processes send to the same receiver, an administrator repeats the URL
and hands over a new secret for each one. Designers type names by hand and
cannot see which webhooks exist. Receivers that need a bearer token, such as
Windmill, cannot be used.

A declaration selects events by type only. A webhook that needs one step
receives data about every step, and the receiver must be trusted to ignore the
rest.

Binding changes leave no record in the system log (ADR-0043).

## Decision

### Step filters

1. An entry in `events` is an event type, or an event type and a step ID:

   ```xml
   <pw:webhook name="finance" events="RunCompleted StepCompleted::draft StepCompleted::review"/>
   ```

2. `StepActivated`, `TaskCreated`, `TaskSubmitted`, `ActivationClosed` and
   `StepCompleted` accept a step. The step is the BPMN element ID, which these
   events carry as `step`. Repeat the entry to select several steps.
3. An event type without a step selects every step of that version. The editor
   says so.
4. Deployment refuses an unknown step, a step on a `Run*` event, a repeated
   entry, and an event type that appears both with and without a step.
5. The engine applies the filter before it writes the outbox row. A step that is
   not selected leaves no row and sends nothing. The filter does not change the
   payload of the events that are sent.

### Shared webhooks

6. A webhook is a record of the deployment, managed through the API, the CLI and
   Werkbank. It replaces the binding. The bundle still holds only the name, so
   the rule of ADR-0049 stands: where events go is not versioned with the
   process.
7. The name is unique in the deployment and cannot change, because deployed
   versions refer to it. The description and the URL can change.
8. A webhook can be used by every definition, or restricted to one. The
   restriction is a field of the webhook, not a part of its name. A definition
   that names a webhook restricted to another definition is treated as if the
   webhook did not exist. The engine checks this when it records an event and
   again at delivery.
9. Designers and administrators can list, create, change and delete every
   webhook.
10. A definition can name a webhook that does not exist. Deployment succeeds
    with a warning, and matching events are recorded as `unbound`.
11. Deleting a webhook that is in use is allowed. The response to a read lists
    the definitions that name it, so that a client can warn first.

### Authentication and parameters

12. Every delivery is signed, as in ADR-0093. The engine generates the signing
    secret and returns it once.
13. A webhook can also have a bearer token, sent in `Authorization`. This
    replaces the choice between `hmac` and `bearer` in ADR-0023.
14. A webhook can have extra headers and query parameters. Each is plain or
    secret. The engine refuses headers that it sets itself, headers that control
    the connection or the body, and values with control characters.
15. Tokens and secret values are sealed under the secrets ring (ADR-0096), bound
    to the webhook and the field. The API accepts them but never returns them. A
    read shows only that a value is set.
16. A request replaces every setting of a webhook. A secret that it lists
    without a value keeps the stored one. If the request also changes the host
    or port of the URL, the engine refuses to keep a secret: the request must
    set it again or leave it out. Otherwise a person could read a stored token
    by pointing the webhook at their own server.

### Delivery

17. Delivery stays asynchronous, with the timeout, retries and address rules of
    ADR-0093 and ADR-0094. The engine reads the status code and ignores the
    body. There is no synchronous or streaming mode. A process that needs an
    answer needs a service task (ADR-0021).

### Audit

18. The system log records `WebhookCreated`, `WebhookChanged` and
    `WebhookDeleted`, in the transaction of the change. The payload holds the
    webhook name, the names of the changed fields, and the old and new host and
    restriction. It never holds a secret, a header value, a parameter value or a
    full URL, because a URL can contain a token.

### No versions of webhooks

19. A webhook has no versions. A change applies to every later delivery,
    including those of running runs.
20. To change the receiver for new runs only, create a second webhook and deploy
    a version that names it. A run is pinned to its definition version, so
    running runs keep the first webhook.

## Alternatives considered

- **Pin each run to a webhook version.** A running run would keep an address
  after the receiver moved, and a token after it was revoked. The engine would
  then need a way to move running runs to the new version, and would have to
  keep old secrets while any run uses them. Decision 20 gives the same
  protection when someone wants it.
- **Namespaced names**, such as `Draft/finance`. If a local name could hide a
  shared one, creating a webhook could silently redirect events. If it could
  not, the bundle would need a syntax for both. A restriction needs neither. The
  cost is that two definitions cannot each have their own `finance`.
- **Only administrators manage webhooks.** This keeps the control of T-18 but
  makes designers wait for an administrator.

## Consequences

One receiver needs one webhook, however many processes use it. A change or a
fault affects all of them. Processes that share a webhook share its secrets. Two
webhooks with the same URL separate them.

T-18 changes. A designer can send run events to any public address, and can
redirect the events of definitions that others wrote. Designers are trusted with
this, and the system log shows who did it. Submitted form values are still not
sent (ADR-0024), but payloads contain user IDs, run names and free-text reasons.
Private addresses are still refused (T-21).

A restriction prevents mistakes, not abuse, because any designer can remove it.

Existing bindings are not migrated. Their secrets are sealed for a process and a
name, and the same name can have a different URL in each process. Create each
webhook again and give the receiver its new secret. Declarations without a step
keep their meaning.

This decision replaces parts of ADR-0023 (auth modes), ADR-0049 (binding key)
and ADR-0093 (declaration syntax, bindings, and who manages them). Until each
part is built, the specs describe the earlier behaviour.

## History

- 2026-12-25: Proposed.
- 2026-12-25: Accepted.
- 2026-12-25: Step filters built.
- 2026-12-25: Shared webhooks built, in migration `0037`. Decision 16 refuses a
  move that keeps a secret, instead of removing the secret. A webhook that lost
  its token without notice would fail at the receiver.
