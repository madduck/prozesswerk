# Authentication design

This document describes how `prozesswerk` authenticates users, manages sessions,
and syncs group membership. `AGENTS.md` holds the rules; this file holds the
reasoning and the detailed flows.

## Overview

The engine is the only issuer of tokens that the API and WebSockets accept.
Users can authenticate through OIDC or with a local account. Both end in the
same place: the engine issues a short-lived access token and a rotating refresh
token. Only refresh talks to the IdP, and only for OIDC sessions.

## Identity model

Three tables, deliberately separate:

- `user`: `id`, `display_name`, `email`, `is_active`, `locale`. Email is an
  attribute, never a key.
- `identity`: `user_id`, `provider`, `subject`. Primary key
  `(provider, subject)`. Provider is `oidc:<issuer>` or `local`. For OIDC,
  subject is the `sub` claim. For local, subject is the username.
- `local_credential`: `user_id` (primary key), `password_hash`. Kept apart from
  `user` so the OIDC path never touches passwords.

OIDC users are created on first successful login, in the same transaction as
group sync, session creation and provider credential storage. Concurrent first
logins create one account. Missing names default to the subject. Inactive users
cannot sign in. Email and display name refresh from claims on every login and
refresh. Local and OIDC identities are never linked automatically. Linking is an
explicit admin action and is out of scope for now.

## Local accounts

Local auth is off by default and enabled with `AuthConfig.local_enabled`.

- Accounts are created by `pwk users create`. There is no self-registration, and
  no self-service or email-based password reset. Passwords change through
  `POST /users/{id}/password` (ADR-0078), described below.
- Usernames, provider profile fields, group names and audit reasons must be
  valid UTF-8 text without NUL characters. Reject invalid claims before changing
  the profile or memberships.
- Passwords are hashed with argon2id. Local login accepts usernames of 1–255
  characters and passwords of 1–4096 characters. Account creation, bootstrap,
  password changes and administrator sets require at least `password_min_length`
  characters. The default is 12, and the setting may be 1 to 4096 (ADR-0090).
  Changing the setting does not invalidate stored passwords.
- Login checks a dummy hash when the username is unknown, so timing does not
  reveal which usernames exist. Unknown user and wrong password return the same
  response.
- `LoginLimits` sets the number of failed attempts per username and per client
  IP within a fixed window. The window starts at the first attempt for each key.
  The defaults are 5 per username and 30 per IP in five minutes. When either
  limit is reached, refuse attempts until that window expires. Successful logins
  do not reset the counters. Migration `0005` stores the shared counters under
  hashes of the username and IP.
- With `local_enabled` false, the API omits local login from OpenAPI and returns
  404 for that route before validating credentials or headers. Refresh rejects
  existing local sessions. Local users and their data are kept. Disabling is not
  deletion.
- Startup fails if neither OIDC nor local auth is enabled.

## Login entry point

`GET /auth/login` is the single browser entry point. Paths in this document are
relative to `/api/v1`, so `GET /auth/login` means `GET /api/v1/auth/login`.

- By default it redirects straight to the IdP. If OIDC is the only enabled
  method, users never see an intermediate page.
- `?all=1` renders the chooser: OIDC, plus the local form if local auth is
  enabled. With local auth disabled, the chooser offers OIDC only.
- `GET /auth/methods` returns
  `{"oidc": bool, "local": bool, "password_min_length": int}` without a token,
  so a client can show the sign-in controls the deployment enables and the
  password minimum (ADR-0076, ADR-0090).
- `?all=1` changes what is shown and nothing else. No other query parameter may
  change authentication behaviour. `return_to` and `failure_to` change only
  where the browser goes.
- `return_to` defaults to `/`. Use a path starting with one slash, or an
  absolute URL whose exact origin is in `AuthConfig.browser_origins`. The origin
  must use HTTPS, or HTTP on host `localhost` when the development flag is on
  (ADR-0089, ADR-0095). The check rejects paths that start with `//`, contain a
  backslash, or contain ASCII control characters (U+0000 to U+001F), including
  after percent decoding. It runs when login starts at `GET /auth/login`.
- `failure_to` follows the rules of `return_to`. If single sign-on fails, the
  engine redirects there and adds `login_error` to the query: `cancelled`,
  `refused`, `unavailable` or `expired`. Without it, and for an unknown attempt,
  a failure is a problem response (ADR-0122).
- The OIDC redirect uses PKCE, plus `state` and `nonce`, all verified on the
  callback. The `__Host-pw-login` cookie holds the verifier. Migration `0008`
  stores a digest of the request and its browser binding, the nonce, return
  target and expiry. Login attempts expire after ten minutes. A new login in the
  same browser replaces the previous verifier. Starting login removes expired
  attempts. The callback consumes the attempt before code exchange.

Use HTTPS URLs without embedded credentials, whitespace, control characters or
fragments. If you specify a port, use a number from 1 to 65535. This applies to
configured URLs and discovered endpoints. For local development only, you can
[allow HTTP for the `localhost` callback](operations.md#local-development-with-oidc).
The other URL checks and the cookie settings stay the same.

`ProviderConfig` defines the HTTPS issuer, client ID, client secret and scope.
The default scope is `openid profile email offline_access`. The provider must
support discovery, S256 PKCE and `client_secret_basic`. Each login names its
callback URL in the `callback` query parameter. The engine checks it with the
callback rules and stores it with the attempt, then uses the stored value for
the authorisation request and the exchange (ADR-0104). The provider accepts only
URLs registered with it. The exchange must return an ID token and a refresh
token.

The provider ID token verifier accepts RS256 and requires a `kid` from the
configured JSON Web Key Set (JWKS). `iss` must match the issuer and `aud` must
be the client ID as a single string. If present, `azp` must match that client.
The verifier requires a non-empty subject and integer `iat` and `exp` values. It
checks `nbf` if present. Login checks the nonce. Refresh checks the original
subject instead. It reads the time after the provider exchange, because the IdP
stamps `iat` during that call. The API does not use this verifier for incoming
requests.

## Guest assignments (planned)

[ADR-0065](decisions/0065-guest-assignments.md) permits invitations only for
steps that explicitly allow named guests. An invitation identifies one specific
assignment. It cannot grant access to another assignment, even for the same
person or step. Possession of an invitation does not prove a person’s identity.
Never link a guest to an account by email.

The UI removes the invitation from the URL fragment before loading other
resources. After an explicit user action, exchange it once by POST. Check the
assignment on every request. Invalidate access when the assignment ends or
changes. Guest sessions have no account privileges.

## Sessions and tokens

Every successful login creates a row in `session` and returns a token pair.
`SessionConfig.session_ttl` defaults to one week. If you override it, use a
positive duration. This lifetime starts at login. Rotation never moves the
expiry. Migration `0004` stores the current digest on `session` and previous
digests in `spent_refresh`.

- **Access token:** JWT signed with HS256 using a secret from settings. Lifetime
  5 minutes, fixed in code (`SessionConfig.access_token_ttl`). It is not
  configurable. Claims: `sub` (user id), `sid` (session id), `aud`
  (`prozesswerk`), `iat`, `exp`. Use a random signing secret of at least 32
  bytes. Verification requires exactly these five claims, pins HS256 and rejects
  all other algorithms, including `none`. The token is valid from its issue time
  up to, but not including, its expiry.
- **Engine refresh token:** opaque random value of at least 256 bits, returned
  once. The server stores its SHA-256 hash in `session` with `user_id`,
  `provider`, `expires_at` and `revoked_at`. Keep spent hashes linked to the
  session until expiry.
- **Provider refresh token:** for OIDC only, store a separate encrypted
  credential on the server (ADR-0058). Migration `0007` adds
  `provider_credential`, keyed by session ID. It stores only the key ID and
  ciphertext with its nonce. Encryption binds the credential to the provider,
  user and session. Delete it on revocation or expiry. Never log it or return it
  to a client.
- **Rotation:** each refresh issues a new refresh token and invalidates the old
  one.
- **Reuse:** presenting an already-rotated refresh token revokes the session.
  Treat it as compromise.
- **Revocation:** setting `revoked_at` ends the session. It is checked at
  refresh, so the staleness bound is the access token TTL. API and WebSocket
  requests do not query the session table.
- **Deactivation:** an administrator sets `is_active` to false with
  `POST /users/{id}/deactivate` or `pwk users deactivate`. The user’s open
  sessions end in the same transaction, so refresh fails for every provider.
  Access tokens already issued last until the access token TTL (5 minutes).
  Deactivation is refused while the account holds waiting tasks, and for the
  last active administrator (ADR-0077).
- **Reactivation:** an administrator sets `is_active` to true again with
  `POST /users/{id}/reactivate` or `pwk users reactivate`. The account can sign
  in again, but sessions that deactivation ended stay ended. Login itself never
  reactivates an account (ADR-0085).
- **Admin revocation:** administrators revoke a user's sessions through
  `POST /users/{id}/sessions/revoke` or the CLI. Each revocation is recorded in
  the system log with a reason (ADR-0046).

Only the engine verifies access tokens. If another service must verify them,
move to asymmetric signing first and record that decision below.

## Password changes

`POST /users/{id}/password` sets a local password. The new password has at least
`password_min_length` characters (12 by default) and at most 4096. The request
needs an `Idempotency-Key`.

- An account holder changes their own password with `current_password`. The
  check uses the login limits and counts failures for the same username and IP
  as login. A wrong password returns 403 `current_password_incorrect`. A limited
  account returns 429.
- An administrator sets another account’s password without the current one.
- The change ends the account’s other sessions in the same transaction. The
  holder keeps the session that made the request. An administrator’s change ends
  all of the target’s sessions. Access tokens already issued last until the
  5-minute TTL.
- The change is recorded as `PasswordChanged`, with the actor and the account.
  Each ended session is recorded as `SessionRevoked` with the reason “password
  changed”.
- A retry with the same key returns 204 when the new password matches the stored
  hash. It does not ask for the current password again. A different password
  under that key returns 409 `idempotency_conflict`.
- Accounts without a local password, such as identity-provider-only accounts,
  return 404.

## Display names

`POST /users/{id}/display-name` sets the display name of a local account. The
holder may change their own name, and an administrator may change any local name
(ADR-0086). The name is trimmed and must have 1 to 255 characters. It may not
contain control or format characters (Unicode categories Cc and Cf). The request
needs an `Idempotency-Key`.

- Identity-provider accounts cannot be renamed here, and return 404. Their names
  come from the provider’s claims at each login, so an edit would be
  overwritten.
- The change is recorded as `DisplayNameChanged`, with the old and new names. A
  change to the name the account already has records nothing.
- A retry with the same key returns 204 and does not rename again. A different
  name under that key returns 409 `idempotency_conflict`.

## Language

`PUT /auth/me/locale` stores the caller’s language as a tag such as `de` or
`de-CH`, or clears it with null (ADR-0118). `GET /auth/me` returns it. Local and
identity-provider accounts work the same way. Login and refresh never change it,
and the provider’s `locale` claim is ignored. The engine does not use the value
yet.

## Interface settings

`user_preferences` holds one JSON object per person and interface: `user_id`,
`client` and `data`, with primary key `(user_id, client)` (ADR-0119). A person
reads and changes only their own, through `/auth/me/preferences/{client}`. An
object may have 16 KiB, and a person may have 10. The engine never reads the
values, and they never affect access.

## Group membership

Migration `0002` creates the identity and membership tables. The `group` table
has a UUID primary key and a unique name. The migration creates the empty
`Administrators` group. Each membership row records its source.

- `group_membership`: `user_id`, `group_id`, `source`. Primary key
  `(user_id, group_id, source)`. Source is `oidc` or `local`.
- OIDC sync writes only `oidc` rows. Admin actions write only `local` rows.
- A user's effective groups are the union of both sources.
- Authorisation reads this table. Group claims in any token are never trusted
  for authorisation.

Active administrators can create groups and local accounts, list users and
groups, and change local memberships (ADR-0067). A new account starts without
groups. Removing a local administrator grant requires an active administrator
with an enabled login method to remain. This cannot prevent an identity provider
from withdrawing its own grants.

## Group sync

The IdP is the source of truth for `oidc` rows only. Sync runs on initial OIDC
login and on every OIDC refresh. Nothing else writes `oidc` rows.

1. Read the groups claim from the validated ID token. The name comes from
   `OIDCConfig.groups_claim` (default `groups`). Azure AD may send a different
   claim or group IDs; the config controls this. If present, the claim must be a
   list of strings. Reject any other value before changing memberships.
2. A missing claim means an empty set, so the user loses all `oidc` groups. Log
   a warning on refresh, since this usually means a misconfigured IdP scope.
3. Serialise replacements for the same user. Replace the user's `oidc` rows with
   the distinct known groups in the claim. Never touch `local` rows.
4. Ignore unknown group names. `OIDCConfig.autocreate_groups` can create them,
   but it is off by default in every environment, including development. Anyone
   who can create a group in the IdP could otherwise create groups here. An IdP
   user whose claim names `Administrators` is an administrator only if that
   group already exists, for example from bootstrap or `pwk groups create`.
5. Sync and login writes share one transaction. A failed sync must not leave a
   partial membership set.

`sync_groups` in `prozesswerk.auth.groups` handles membership replacement for
both login and refresh.

## Refresh flow

`POST /auth/refresh` with a refresh token:

1. Look up the session by the engine token’s hash. Serialise refreshes for the
   session and check the hash again. If the token was already rotated, commit
   the revocation and credential deletion before returning 401.
2. Reject if the session is revoked or expired, if the user is deactivated, or
   if the provider is `local` and local auth is disabled. On expiry, erase any
   remaining provider credential before returning 401. Do not contact the
   provider or change the expiry time.
3. For an OIDC session, decrypt and exchange only the provider refresh token at
   the IdP’s token endpoint with the `refresh_token` grant. Validate the
   returned ID token (`iss`, `aud`, `exp`, signature via JWKS). If it has no ID
   token, fetch claims from userinfo once, during refresh only. Both paths must
   match the session’s provider subject. Update the profile and run
   `sync_groups`. If the exchange fails, times out or returns invalid claims,
   revoke the session, erase the encrypted credential and return 401. Do not
   retry.
4. For a local session, skip the IdP entirely.
5. Rotate the engine refresh token. If the provider returns a replacement,
   encrypt it and replace the old credential in the same database transaction.
   Otherwise keep the current credential. Encrypt it with the active key and a
   fresh nonce in either case. Return the new engine token pair only after
   commit.

## API and WebSocket authentication

- Browsers carry the engine tokens in `__Host-pw-access` and
  `__Host-pw-refresh`. Both are `HttpOnly`, `Secure`, `SameSite=Lax` session
  cookies for the issuing host and path `/`. Login and refresh replace both. The
  API reads the refresh cookie only for a cookie refresh request.
- Other clients send `Authorization: Bearer <token>`.
- Validation checks signature, `aud` and `exp`. It does not contact the IdP and
  does not query the session table.
- By default the API sends no CORS headers. For a trusted sibling in
  `AuthConfig.browser_origins`, `/api/v1/` allows credentialed `GET`, `POST`,
  `PUT`, `PATCH` and `DELETE` requests (ADR-0064), with the origin rule below.
  Preflight needs no session. Every POST, PUT, PATCH and DELETE requires
  `X-Prozesswerk-Request: 1`. Cookies stay on the engine host.
- Cookie-authenticated WebSocket upgrades must match an exact `Origin` in
  `browser_origins`, or the engine's own `origin`. Browsers send cookies on
  cross-origin WebSocket requests, so without this check a malicious site can
  open an authenticated socket.
- An origin must use HTTPS, or HTTP with host `localhost` and an optional port
  when `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is on (ADR-0089, ADR-0095). Other
  HTTP origins, including `127.0.0.1`, are refused even when listed. The same
  rule applies to CORS, `return_to` and WebSocket upgrades.
- Tokens never go in query strings. They leak into logs and proxies.
- Reject before accepting the socket if validation fails.
- WebSocket upgrades do not accept query strings. The shared dependency closes
  the socket with code `4401` at the token’s `exp`, even when the connection is
  idle. The client refreshes and reconnects.
- Permission checks inside a connection re-read group membership from the
  database, not from the token captured at connect time.
- The updates socket checks for each notice that the caller started the run, is
  or was one of its actors, or is declared for a step that is still ahead
  (ADR-0072, ADR-0091, ADR-0106). Auditors and administrators get every notice
  instead.

## Command-line interface

### Libraries

- **Typer** for commands, declared with type hints.
- **pydantic-settings** for configuration. Precedence is flags, then
  environment, then the TOML file, then defaults. Invalid values fail at
  startup. The CLI requires an HTTPS origin unless the configured host is
  `localhost`, where it also accepts HTTP for development (ADR-0011).
- **httpx2** as the HTTP client. It is maintained by the Pydantic team and
  requires Python 3.11 or later. Confirm that its test transport works with the
  API test harness before relying on it.
- **platformdirs** for config and data locations.

### Login

The engine brokers the login, so the CLI never handles IdP tokens.

- **Device flow (preferred).** The CLI calls `POST /auth/cli/device`. The engine
  starts the device authorisation grant with Authentik and returns the user code
  and verification URI, plus the code-prefilled `verification_uri_complete` when
  Authentik offers it. The CLI prints the complete URI in that case, and the
  plain URI with the code otherwise. The CLI polls `POST /auth/cli/token`. The
  engine polls Authentik on its behalf. Migration `0009` stores the encrypted
  provider device code, the engine ticket digest, expiry and next allowed poll.
  Each poll locks its grant. After approval, the engine verifies the ID token,
  synchronises the profile and groups, creates a session and returns an engine
  token pair. The CLI saves only the engine refresh token. When standard input
  is a terminal and `xdg-open` is installed, the CLI offers to open the page
  itself.
- **Loopback redirect (planned, not implemented).** This is the intended
  fallback when device flow is unavailable (US-AUTH-05). The CLI would start a
  listener on `127.0.0.1` and open the browser login. The engine would redirect
  back to the loopback address with a one-time code, which the CLI would
  exchange for an engine session. Authentik would be configured with the regular
  expression `http://127\.0\.0\.1:\d+/callback` as an allowed redirect URI, so
  any port would work. The pattern would cover only that path on loopback. Until
  this ships, there is no fallback.
- **Local accounts.** `pwk auth login --local` prompts for the password and
  posts it to the local login endpoint.

After login the CLI stores the refresh token and renews its access token through
`POST /auth/refresh`, like any other client. On POSIX the CLI locks its state
directory during rotation and replaces a mode 0600 file for each server origin.
It refuses a token file owned by another user or with a different mode. Logout
removes the file after the server confirms revocation.

### Errors and diagnostics

- A command accepts `--verbose` (`-v`) and `--quiet` (`-q`). By default the CLI
  shows the failure cause behind its error message, at INFO level. `--verbose`
  also logs each HTTP request and response status. `--quiet` reduces the output
  to the error message alone. The `httpx2` and `httpcore2` loggers are capped at
  INFO under `--verbose` because their DEBUG output includes request headers,
  and the `Authorization` header carries the engine token.
- A failure prints one sentence that names the cause: no server configured, an
  invalid server URL, an unreadable configuration file, an unreachable server, a
  rejected login, a missing or ended session, rate limiting, or the HTTP status
  and path the server answered. Rejected values are never echoed back, so a
  mistyped secret cannot leak into the terminal.

### Admin group

Admin rights come from membership of the group named `Administrators`.
Membership can arrive from either source:

- An Authentik group named `Administrators`, synced as an `oidc` membership.
- A `local` membership, assigned by another admin.

Because unknown group names are ignored, the `Administrators` group must exist
before any sync. A migration seeds it. Its name is fixed in code, not
configuration.

### Bootstrap

On the server, `pwk admin bootstrap USERNAME` uses the database directly
(ADR-0009). The CLI prompts for the password twice, refuses one shorter than
`password_min_length` (read from the same environment as the server), and stores
only an Argon2id hash. It refuses an existing local username or any existing
administrator membership, including one from OIDC. Concurrent attempts can
create at most one administrator.

The account, local membership and `AdminBootstrapped` event commit together. The
event records the database login as actor and the new user ID as subject. The
command prints the ID only after commit. It does not change `local_enabled`.

### Keeping the CLI and API in sync

- Routes and CLI commands share schemas from `prozesswerk.schemas` (ADR-0117).
- A test lists every route. Each must map to a CLI command or to an exemption
  with a reason. A new route without either fails the build.
- CLI tests run against the real application through the API test transport, not
  a mock server.

## Decisions

The decisions behind this document are recorded in `docs/decisions/`. ADR-0001
to ADR-0012 record identity, sessions, local accounts, groups, the CLI and its
login. Cite one where a rule depends on it. ADR-0008 is superseded by ADR-0046.

## Test coverage

OIDC:

- First login creates the user; repeat login updates attributes.
- Group addition and removal take effect on login and on refresh.
- A missing groups claim removes all `oidc` groups.
- Unknown group names are ignored unless `autocreate_groups` is enabled.
- An expired access token closes a WebSocket.

Local:

- Local login returns 404 when disabled, and refresh rejects existing local
  sessions.
- Unknown username and wrong password return the same response.
- Repeated failures are rate-limited.
- Passwords are stored only as argon2id hashes.

Login entry point:

- `GET /auth/login` redirects to the IdP by default.
- `?all=1` shows only the enabled methods.
- Startup fails when no login method is enabled.

Sessions:

- Refresh rotates the token, and the old one stops working.
- Reuse of any spent engine token revokes the session, even after several
  rotations.
- Two concurrent refreshes with the same token cause at most one provider
  exchange.
- Only the mock provider receives the provider token. Check both replacement and
  retention, key rotation, ciphertext substitution, revocation and expiry.
- Check that local sessions have no provider credential and logs contain no
  tokens.
- A deactivated user cannot refresh. A revoked session cannot refresh.
- Access tokens signed with any algorithm other than HS256, including `none`,
  are rejected.

Group membership:

- OIDC sync leaves `local` rows alone, and local rows survive OIDC login and
  refresh.
- Effective groups are the union of both sources.

WebSockets:

- A cookie-authenticated upgrade from a disallowed `Origin` is rejected.

CLI:

- Every API route maps to a CLI command or an exemption with a reason.
- Device login stores only the engine refresh token, with mode 0600.
- Local login works over HTTP at `localhost`. The CLI rejects HTTP on other
  hosts and rejects URLs with credentials, non-root paths, query strings or
  fragments. HTTP and HTTPS keep separate refresh tokens.
- `admin bootstrap` refuses to run when an admin already exists.
- Admin-only commands are rejected for non-admin users.
