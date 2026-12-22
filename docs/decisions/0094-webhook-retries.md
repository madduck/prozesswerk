# ADR-0094: Webhook delivery retries

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/operations.md`, `docs/data-model.md`
- **Date:** 2026-12-22

## Context

ADR-0093 makes one attempt for each outbox row, so a receiver that is down for
one event misses it. ADR-0021 sets the `standard` retry policy: four attempts,
with waits of one, five and thirty minutes. `docs/processes.md` sets its jitter
at 0.1. Neither ADR says how jitter is spread, and neither defines the error
classes that count as transient. ADR-0021 also requires the next attempt to be
enqueued in the same transaction as the record of the failure (ADR-0030).

## Decision

1. **Schedule.** A failed attempt is retried after the wait for the next attempt
   in the `standard` policy: 1, 5 and 30 minutes. Each wait is stretched or
   shortened by up to 10 per cent, with the factor drawn uniformly. The schedule
   is a pure function, `retry_wait` in `notifications/retries.py`. The caller
   passes the random draw, so tests fix it. The policy is not configurable per
   binding.
2. **Which failures are retried.** Transport errors, `dns`, `http_408`,
   `http_429` and `http_5xx` are retried. `dns` is a failed name lookup: no such
   name, a timeout, or a temporary resolver failure. Everything else stops at
   once: `unsafe_target`, `secret`, other client errors and every redirect
   (`http_3xx`, since redirects are not followed). A name that resolves to any
   address that is not public is `unsafe_target`, even when another address is
   public. ADR-0021 does not define these classes, so this list is ours.
3. **Mechanism.** The retry is a PgQueuer job, enqueued with
   `execute_after=wait` on the same connection as the attempt's outcome. The
   enqueue, the `attempts` update and the `last_error_class` update commit
   together. PgQueuer 2.3.1 accepts `execute_after` as a `timedelta` in
   `enqueue`, and it stores the due time as `NOW() + interval`. The due time is
   therefore set by the database clock, not by the injected clock.
4. **Row state.** A row waiting for a retry stays `pending`. `attempts` counts
   every attempt, and `last_error_class` holds the class of the latest failed
   attempt. That value stays after a later success, so an operator can see that
   a delivery needed a retry. A row becomes `failed` when a failure is terminal,
   or when the fourth attempt fails. In either case no job is enqueued.
5. **No migration.** The `notification` table already has `attempts`,
   `last_error_class` and `pending`. The next due time lives in the PgQueuer
   queue, so it needs no column.
6. **Logging.** A failed attempt still raises `DeliveryFailed`, so PgQueuer
   records the failed job in its log. The error is a class name only. Response
   bodies and secrets are never recorded.
7. **Where retries run.** The consumer runs in the server process (ADR-0093). A
   crashed API process stops retries until it restarts. Jobs that are due in the
   meantime are not lost. They stay queued, and the next consumer delivers them.
8. **Order.** Retries break the sequence order that ADR-0023 and ADR-0093
   promised. A retried event is delivered after later events of the same run.
   Receivers order by `seq`. Delivery stays at least once, and `webhook-id` lets
   a receiver ignore a repeat.

## Consequences

Transient receiver faults no longer lose events. A receiver that is down for
less than about 36 minutes, measured from the first failure, gets the event
after it recovers.

The guarantee of sequence order is weaker. A receiver that needs strict order
must sort by `seq` and wait for gaps. Keeping the promise would need one job at
a time for each run, so a retry would hold back the run's later events. That is
a larger design, and it is deferred until a receiver needs it.

A failed lookup is retried as `dns`, because the resolver reports its failures
apart from its address answers. A name that does not exist is retried too, since
a lookup cannot tell a typing error from an outage. Such a row fails after the
fourth attempt, about 36 minutes after the first.

The schedule cannot be changed without a code change. Each policy would need its
own ADR.

A crash after a successful post, but before the commit, repeats the post. This
was already true under ADR-0093.

## History

- 2026-12-22: Accepted.
- 2026-12-22: DNS lookup failures are retried as `dns`. Decision 2 changed. The
  check for refused addresses is unchanged, and a refused address stays
  terminal.
