# ADR-0054: Encryption key from the deployment secret store

- **Status:** Accepted
- **Specs:** `docs/operations.md, docs/data-model.md`
- **Date:** 2026-12-13

## Context

Webhook secrets and bearer tokens must be encrypted at rest. A cloud key service
would add a dependency and a cloud account we do not want for now.

## Decision

The master encryption key is supplied at startup from the deployment's secret
store, through the environment or a mounted file. It is never written to the
database or to the repository. Each ciphertext records its key id. Rotation adds
a key, re-encrypts in a worker job, and retires the old key, recording the
retirement in the system log.

## Consequences

No cloud dependency. The security of stored webhook secrets depends on the
secret store and on file permissions at the host, which the operator must
manage.

## History

- 2026-12-13: Accepted.
- 2026-12-22: Webhook binding secrets have their own ring, set with
  `PROZESSWERK_SECRETS__*` (ADR-0096). The master key rule still applies to both
  rings.
