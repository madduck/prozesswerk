# ADR-0096: A separate secrets key ring for webhook bindings

- **Status:** Accepted
- **Specs:** `docs/operations.md`, `docs/api.md`
- **Date:** 2026-12-22

## Context

ADR-0093 seals webhook binding secrets under the key ring that ADR-0058 defines
for OIDC provider refresh credentials, which lives under `federation`. The
binding routes therefore exist only when an identity provider is configured. A
deployment that wants webhooks alone must run an identity provider too. The two
secrets have different owners and different rotation needs, so they should not
share one ring.

## Decision

1. Webhook binding secrets have their own key ring, the secrets ring. It is set
   with `PROZESSWERK_WEBHOOKS_ACTIVE_KEY` and `PROZESSWERK_WEBHOOKS_KEYS`. It
   has the shape and validation of the federation ring: an active key ID, and a
   JSON object that maps key IDs to base64-encoded 32-byte AES-256 keys. The
   server refuses to start with an invalid ring.
2. The federation ring (`PROZESSWERK_OIDC_ACTIVE_KEY` and
   `PROZESSWERK_OIDC_KEYS`) seals OIDC provider refresh credentials only
   (ADR-0058). Its behaviour does not change.
3. The two rings do not read each other's variables. The secrets ring does not
   depend on any federation setting.
4. The binding routes and the delivery consumer exist while the secrets ring is
   configured, with or without an identity provider. Without it, the routes are
   not mounted, and the server logs one warning at startup that says so.
5. The master key rule of ADR-0054 still applies to both rings. Keys come from
   the secret store, never from the database or the repository. Each ciphertext
   records its key ID.
6. Rotation adds a key and makes it active. The old key stays in the ring for
   reads. An operator removes the old key once no binding records its ID. The
   planned worker job that re-encrypts bindings is deferred (see
   `docs/notes-to-future-self.md`).
7. A binding that cannot be opened (its key ID is missing, or its ciphertext
   does not authenticate) makes deliveries fail with error class `secret`. The
   server logs the binding by process and name, and says to re-bind it. The log
   never shows ciphertext. Re-binding means removing the binding and creating it
   again, which issues a new secret. A `PUT` that changes only the URL keeps the
   sealed secret, so it cannot repair an unreadable binding.
8. No data migration is written. Bindings sealed under the federation ring
   before this change cannot be opened by the secrets ring. An operator re-binds
   them. The receiver must then take the new secret.

## Consequences

Webhooks run without an identity provider. An operator manages two rings and two
sets of variables. Removing an old key without checking first makes the bindings
that use it unreadable, and each of them then needs a re-bind. The server cannot
yet record a key retirement in the system log, as ADR-0054 describes. That
record waits for the rotation job.

## History

- 2026-12-22: Accepted.
- 2026-12-25: The ring seals the secrets of shared webhooks (ADR-0112). To
  repair an unreadable bearer token or parameter, set it again. An unreadable
  signing secret still needs the webhook to be created again.
- 2026-12-28: The federation ring is read from `PROZESSWERK_OIDC_ACTIVE_KEY` and
  `PROZESSWERK_OIDC_KEYS` (ADR-0136).
- 2026-12-29: The secrets ring is read from `PROZESSWERK_WEBHOOKS_ACTIVE_KEY`
  and `PROZESSWERK_WEBHOOKS_KEYS` (ADR-0136).
- 2026-12-29: A ring with one key needs no active key ID. This applies to both
  rings.
