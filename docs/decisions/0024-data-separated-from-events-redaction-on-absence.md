# ADR-0024: Data separated from events, redaction on absence

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Form data may be personal and may later need erasing, but the audit record must stay complete.

## Decision

Events reference data records by id and store field names, types and hashes. A missing data record is read as redacted, and the event stays valid. Retention and erasure policy is deferred.

## Consequences

Replay after redaction is not supported. The event log, which carries the quorum results and actor sets, is the audit record.

## History

- 2026-12-13: Accepted.
