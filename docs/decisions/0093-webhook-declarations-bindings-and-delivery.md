# ADR-0093: Webhook declarations, bindings and delivery

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`,
  `docs/operations.md`
- **Date:** 2026-12-22

## Context

ADR-0023 fixes the envelope, the signing and the outbox. ADR-0049 fixes the
split between declaration and binding. Neither says how a designer writes a
declaration, which values a binding takes, or what the first delivery slice must
do. ADR-0020 is verified, so the job queue can carry the outbox.

## Decision

1. **Declaration.** A process declares a webhook as an extension element of the
   process, next to its participants and start rule:

   ```xml
   <pw:webhook name="finance" events="RunStarted TaskSubmitted"/>
   ```

   `name` matches `[a-z][a-z0-9-]{0,62}` and is unique within the process.
   `events` is a space-separated, non-empty list of run event types, with no
   repetition. The declaration takes no URL, secret or other attribute, so a
   bundle never carries a deployment value. Deployment refuses an invalid
   declaration with a definition error (`invalid_webhook`, `duplicate_webhook`).
   The declaration is stored per version in `definition_declared_webhook`.

2. **Process key.** Bindings and outbox rows use the definition name, which is
   the key that versions share.

3. **Bindings.** `PUT`, `GET` and `DELETE` on
   `/api/v1/webhook-bindings/{process}/{name}` and the list. Administrators only
   (ADR-0049). The body holds one value, the `url`. It must be HTTPS, without
   credentials or a fragment, and every address it resolves to must be public.
   Otherwise the request fails with `webhook_target_refused`. The name must be
   declared by the latest version of the process. A `PUT` that creates a binding
   generates the secret and returns it once, with status 201. A `PUT` that
   changes the URL keeps the secret and returns 200. Standard Webhooks secrets
   have the form `whsec_` and 32 random bytes in base64. The secret is sealed
   with AES-256-GCM under the secrets ring of ADR-0096, with the process and the
   name as additional data, and its key id is stored beside it (ADR-0054). Only
   the `hmac` auth mode exists in this slice.

4. **Outbox.** Each run event is written in the transaction that records it
   (`_event`). For every declared webhook of the run's version that receives the
   event type, the engine inserts one `notification` row. With no binding, the
   row has `reason = unbound` and status `failed`. With a binding, the row is
   `pending`, and a PgQueuer job `webhook_delivery` is enqueued in the same
   transaction (ADR-0020). A second receiver for the same event gets its own
   row.

5. **Delivery.** The job reads the row, then the binding at send time, then the
   event. It posts a CloudEvents 1.0 JSON envelope. `id` is `<run>:<seq>`,
   `source` is `urn:prozesswerk:engine`, `type` is `prozesswerk.<EventType>`,
   `subject` is the run id, and `data` is the event payload as stored. The
   headers are `webhook-id` (the row id), `webhook-timestamp` (the injected
   clock, in seconds) and `webhook-signature`, which is `v1,` followed by the
   base64 HMAC-SHA256 of `id.timestamp.body`. The request has a ten-second
   timeout and follows no redirects.

6. **Address rule (T-21).** Each address must be globally routable, as Python's
   `ipaddress` module defines it (`is_global`). Private, loopback, link-local,
   shared, multicast and reserved addresses are refused. An IPv4-mapped IPv6
   address is judged by its IPv4 part. The check runs at binding and again at
   delivery. Delivery connects to the address that passed, and sends the host
   name in `Host` and in the TLS server name. So the check and the connection
   cannot resolve to different addresses. The resolver and the HTTP transport
   are injected. No configuration can relax the rule.

7. **Retries.** None. Each job makes one attempt. A failed attempt sets the row
   to `failed` with `last_error_class` (`secret`, `unsafe_target`, `transport`
   or `http_<status>`), then raises, so PgQueuer records the failed job in its
   log. A later event is delivered on its own.

8. **Order.** Each server process runs one consumer with a concurrency limit of
   one. A single process delivers the events of a run in sequence order, and
   several processes do not guarantee it. A failed event leaves a gap, and
   nothing resends it.

9. **Consumer placement.** The consumer runs in the server process, and only
   while the secrets ring is configured. ADR-0025 asks for one worker. A
   separate worker process is deferred.

10. **Key source.** The key ring is the secrets ring of ADR-0096, set with
    `PROZESSWERK_WEBHOOKS_*`. Binding routes exist only when that ring is
    configured. An identity provider is not needed.

11. **Deferred.** Bearer auth, secret rotation, `GET /webhooks/{id}/deliveries`,
    pruning (ADR-0050), system webhooks and `/api/v1/webhooks`, email, the
    `NotificationSent` and `NotificationFailed` events, retry policies, and
    escalation events. Each is listed in `docs/notes-to-future-self.md`.

## Consequences

A designer can name a webhook and its events in the bundle. A deployer can point
it at an address, and move it later without a new version. A missing binding
shows up as `unbound` rows, so the gap is visible. A crash during a call can
repeat it, as ADR-0023 allows. Otherwise the events that succeed arrive in
sequence order.

Receivers get no retry. A receiver that is down for one event misses it. The
run's events remain in the log, and an operator can see the failed rows. A
resend tool, and the retry policy that would drive it, are deferred.

The list endpoint returns every declared name in one response, with no paging.
The number of declared names is small. This departs from the conventions in
ADR-0045 and is recorded here.

Binding routes depend on the secrets ring (ADR-0096), not on the identity
provider, so a deployment can bind webhooks without one.

## History

- 2026-12-22: Accepted.
- 2026-12-22: Delivery built. The error class `secret` covers a secret that
  cannot be opened. Redirects are refused, and the consumer runs in the server.
- 2026-12-22: Retries built (ADR-0094). Decision 7 (no retries) is superseded.
  Decision 8 is weakened: a retried event may arrive after later events of its
  run, so receivers order by `seq`.
- 2026-12-22: Receivers sort a run's events by the envelope's top-level `seq`.
  Arrival order is not sequence order once retries exist (ADR-0094). The field
  is pinned by `test_envelope_is_a_cloudevent_without_extra_fields`.
- 2026-12-22: Decisions 3, 9 and 10 use the secrets ring of ADR-0096 instead of
  `federation.keys`. The binding routes no longer need an identity provider.
- 2026-12-25: ADR-0112 extends decision 1 with step filters and replaces
  decisions 2 and 3 with shared webhooks.
