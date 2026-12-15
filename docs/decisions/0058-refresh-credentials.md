# ADR-0058: Separate engine and provider refresh credentials

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/operations.md`
- **Date:** 2026-12-15

## Context

The engine verifies a token that the client presents. For OIDC sessions it must
also present a different token to the identity provider. A hash can verify the
client token but cannot recover the provider token.

## Decision

Store only SHA-256 digests of engine refresh tokens on the server. Keep spent
digests linked to their session until expiry to detect reuse.

Keep the provider refresh token in a separate encrypted server-side credential
bound to the OIDC session. Use authenticated encryption and bind the session ID
and provider to the ciphertext. Use the key IDs and rotation process in
ADR-0054. Replace the credential when the provider rotates it. Delete it on
revocation or expiry. Never send provider tokens to clients or write tokens to
logs.

Use `cryptography` directly for AES-256-GCM. Prefix each ciphertext with a fresh
12-byte random nonce. Authenticate the purpose, session UUID, user UUID and
provider as associated data. A key ID selects a 32-byte key from the deployment
secret store. New writes always use the active key.

Resolve exactly one identity for this session’s user and provider. Reject
ambiguous identities until account linking specifies a session-to-identity key.
Take the user lock before the session lock, as administrative revocation does.
If the exchange fails or its result cannot be authenticated, end the session
rather than risk repeating an exchange that spent the credential. Never fall
back to userinfo when an ID token is present but invalid.

## Consequences

Serialise refreshes for a session. Recheck the digest before contacting the
provider. Commit the replacement credential and engine token rotation together.
A provider exchange cannot share the database transaction. If a replacement is
lost, the user must log in again. Do not retry with a spent credential.

## History

- 2026-12-15: Erase the provider credential when refresh encounters an expired
  session, even before the next cleanup pass. Expiry is not revocation.

- 2026-12-15: Specify lock order, subject binding and failed refresh handling.

- 2026-12-15: Accepted separate storage and rotation for provider credentials.
- 2026-12-15: Approved `cryptography` and specified the envelope for migration
  `0007`.
- 2026-12-15: Migration `0004` stores engine digests and their session links. A
  deployment supplies a fixed session lifetime. A concurrent repeat revokes the
  winner’s session.
