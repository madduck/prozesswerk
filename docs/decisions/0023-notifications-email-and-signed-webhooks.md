# ADR-0023: Notifications: email and signed webhooks

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Actors must learn about tasks without polling, and integrators need the same
events. Outbound HTTP from the server can reach internal networks. A standard
envelope is easier to version than a bespoke one.

## Decision

Two channels: email through an SMTP relay, and webhooks. Webhook bodies are
CloudEvents JSON envelopes. Each delivery is signed with HMAC-SHA256 over the
raw body, sent in `X-Prozesswerk-Signature`. Notifications are written to an
outbox in the event transaction and delivered by a job. Webhook URLs that
resolve to private, loopback or link-local addresses are refused, checked after
DNS resolution. Notification bodies are not stored in events.

## Consequences

Other channels are out of scope until recorded here.

## History

- 2026-12-13: Accepted.
- 2026-12-13: Webhook body changed to a CloudEvents envelope.
- 2026-12-13: Webhooks may subscribe to any run event type, optionally limited
  to one definition. System events are subscribable by administrator-owned
  webhooks only. Delivery is at least once, in sequence order per run. See
  processes.md, Webhook subscriptions.
- 2026-12-13: Extensibility. Events are not changed by channels. A new channel
  adds a delivery adapter and a value for the subscription channel field. The
  outbox and event log stay as they are.
- 2026-12-13: Signing follows the Standard Webhooks specification: `webhook-id`,
  `webhook-timestamp` and `webhook-signature`, with HMAC-SHA256 over
  `id.timestamp.body`. Receivers reject timestamps more than five minutes from
  their clock. Replaces the earlier custom header.
- 2026-12-13: Bearer authentication added as an explicit per-subscription
  option, default off, for receivers that cannot verify signatures. Recorded as
  weaker. The token is stored encrypted, because it must be sent.
- 2026-12-13: Confirmed: `hmac` is the default auth mode; `bearer` is opt-in per
  subscription.
- 2026-12-13: Process webhooks are declared in the definition and bound per
  deployment (ADR-0049). System webhooks remain administrator subscriptions.
- 2026-12-22: The first delivery slice is recorded in ADR-0093. Bearer, system
  webhooks, email and retries remain open.
- 2026-12-22: Webhook retries built (ADR-0094). Delivery is still at least once,
  but a retried event may arrive after later events of its run.
- 2026-12-22: Delivery order is per `seq`, not per arrival. Receivers sort a
  run's events by the envelope's `seq` (ADR-0094, ADR-0093).
- 2026-12-22: Development exception. With `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST`
  on, loopback webhook targets (`localhost`, `127.0.0.1`, `::1`) are allowed.
  Private and link-local addresses stay refused (ADR-0095).
- 2026-12-25: ADR-0112 replaces the choice between `hmac` and `bearer`. Every
  delivery is signed, and a bearer token is optional.
