# Operations

Status: draft. How the engine is deployed, configured, upgraded, backed up and
watched. Decisions are listed at the end.

## Components

| Component         | Role                                                                                                                                                         | Count                     |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------- |
| API process       | Serves `/api/v1`, authentication and the device flow. Stateless.                                                                                             | One, for now              |
| Worker process    | Delivers webhooks inside the server process, while the secrets ring is configured (ADR-0093, ADR-0096). Planned: service steps, email, key rotation, expiry. | One per server (ADR-0025) |
| PostgreSQL        | Everything durable: definitions, runs, events, queue tables, system log.                                                                                     | One primary               |
| Reverse proxy     | TLS, request size limits, HSTS.                                                                                                                              | One                       |
| Secret store      | Holds the encryption key and the signing secrets.                                                                                                            | External                  |
| SMTP relay        | Sends email.                                                                                                                                                 | External                  |
| Identity provider | Authentik (ADR-0001, ADR-0011).                                                                                                                              | External                  |

The API runs as a Uvicorn factory, `prozesswerk.api.server:create_server`. While
the secrets ring is configured, the server process also runs the webhook
delivery consumer. That consumer delivers webhooks and nothing else. A separate
worker process, and the other job types, are planned. The consumer connects to
the same database. Each server process runs its own consumer.

The server logs to stderr, one line per record: `LEVEL logger message`, with no
timestamps and no colour. Uvicorn's `--log-level` sets the level for the whole
server (`warning`, `info` or `debug`; default `info`).

At INFO, the server logs each sign-in, as `User <id> signed in with <provider>.`,
and each change request, as `<user id or anonymous> <method> <path> -> <status>`.
A change is any `POST`, `PUT`, `PATCH` or `DELETE` request, including a failed
sign-in. Token refreshes, device-login polls and reads are not logged. Uvicorn's
WebSocket connection lines and the requests to the identity provider are below
INFO.

Background work logs at INFO too. The escalation watch logs its start and each
step it escalates, as `Escalated activation <id>.`. The webhook consumer logs its
start and stop, and each delivered notification, as `Delivered notification <id>
to webhook <name> of process <name>.`. A notification whose webhook is no longer
bound to its process is logged at WARNING and not sent. A failed attempt is
logged at ERROR, including attempts that will be retried.

Webhook retries run in that consumer too. A crashed API process therefore stops
retries until it restarts. The retries wait in the queue, so none is lost, but
none is sent until a server process runs the consumer again (ADR-0094).

Every server process also looks every five seconds for steps whose due date has
passed (ADR-0131). This needs no settings. While no server runs, nothing
escalates. It then happens at the next start. If a step cannot escalate, for
example because the next step has nobody with an active account, the server logs
`Cannot escalate activation` with its ID once and tries again. Add someone who
can do the next step, or cancel the run.

## Availability

The target is 99.9% per calendar month (ADR-0025). That allows about 43 minutes
of downtime a month. With one API process, one worker (planned) and one
database, the database is the single point of failure, and a restart alone may
use a large share of the budget.

Required:

- The API runs under a supervisor that restarts it on failure. Do the same for
  the worker once it exists.
- The database has managed failover (ADR-0055), or a restore that can be
  completed within the recovery target below.

Recovery targets, proposed:

- **RPO** (data loss): 5 minutes, from continuous WAL archiving (planned).
- **RTO** (time to service): 30 minutes, for a failed database host.

## Configuration

Configuration uses pydantic-settings (ADR-0010). The two programs differ. The
server reads environment variables only (`ServerSettings`, in
`src/prozesswerk/api/server.py`). It reads no TOML file and no flags. The CLI
reads flags, then environment, then `config.toml` (`ClientSettings`, in
`src/prozesswerk/cli/client.py`). Both use the models in
`src/prozesswerk/config/`.

- Secrets never appear in the TOML file or in the repository. They come from the
  environment or from files mounted by the secret store.
- Settings are validated at startup. An invalid value stops the process before
  it serves a request.
- Settings groups: `AuthConfig`, `OIDCConfig`, `SessionConfig` and
  `CleanupConfig`. Others are as the specs name them.
- `BundleConfig` (ADR-0048) is not a server setting. It holds fixed limits: 5
  MiB for a bundle, 1 MiB per asset and 64 KiB per template. No environment
  setting exists.

## Secrets

| Secret                               | Used for                                                                                   | Rotation                                                   |
| ------------------------------------ | ------------------------------------------------------------------------------------------ | ---------------------------------------------------------- |
| Encryption key (master)              | Encrypts OIDC provider refresh tokens (ADR-0058) and webhook secrets (ADR-0096, ADR-0112). | See below                                                  |
| Session signing secret               | HS256 for engine tokens (ADR-0007).                                                        | Overlap of one access token lifetime, 5 minutes (ADR-0006) |
| Webhook secrets                      | Signing, for each webhook (ADR-0112).                                                      | Not built. Delete the webhook and create it again.         |
| Webhook tokens and secret parameters | Sent to the receiver, where set (ADR-0112).                                                | Set a new value with `webhooks change`                     |
| SMTP credentials                     | Email relay.                                                                               | Per the relay's policy                                     |
| Identity provider client secret      | If the confidential client is used.                                                        | Per the identity provider's policy                         |

### Encryption keys

The server has two key rings, one for each kind of secret (ADR-0096). The master
keys come from the secret store at startup and are never written to the
database. Each ciphertext records the key ID that encrypted it, stored next to
the ciphertext.

- The secrets ring seals webhook secrets. Set `PROZESSWERK_WEBHOOKS_KEYS` to a
  secret JSON object that maps key IDs to keys. With several keys, also set
  `PROZESSWERK_WEBHOOKS_ACTIVE_KEY` to the ID of the key for new secrets.
  Webhook routes exist only while this ring is set. An identity provider is not
  needed.
- The federation ring seals OIDC provider refresh tokens. Its variables are
  `PROZESSWERK_OIDC_ACTIVE_KEY` and `PROZESSWERK_OIDC_KEYS` (see OIDC below).

Each key is 32 random bytes, encoded in base64. Create one with
`openssl rand -base64 32`. The server refuses to start with an invalid ring. If
the secrets ring is not set, the server logs `Webhooks are off` at startup and
does not serve the webhook routes.

#### Rotating the secrets ring

Rotation adds a key. It does not yet re-encrypt existing secrets.

1. Add the new key to `PROZESSWERK_WEBHOOKS_KEYS`, set
   `PROZESSWERK_WEBHOOKS_ACTIVE_KEY` to its ID, and restart. Keep the old key,
   so existing secrets still open. New secrets use the new key.
2. Find the secrets that still use the old ID. In the database, run
   `SELECT webhook_name, kind, name FROM webhook_value WHERE key_id = 'OLD_ID';`
3. Set each `bearer`, `header` and `query` secret again with
   `pwk webhooks change`. For a `signing` secret, delete the webhook and create
   it again.
4. When the query returns no rows, remove the old key from
   `PROZESSWERK_WEBHOOKS_KEYS` and restart.

If a secret uses a key that is no longer in the ring, its deliveries fail with
error class `secret`. The server log names the webhook and the secret. Set the
secret again as in step 3. The planned re-encryption job will replace steps 2
and 3. It will also record the retirement in the system log, as ADR-0054 asks.
Until then, no log entry records a retirement.

### Outbound webhook targets

A webhook's host must resolve only to public addresses (T-21). The engine checks
the answers when a webhook is saved, and again at delivery, and connects only to
an address it has checked. Private, link-local and other non-public addresses
are refused. Loopback addresses are refused unless the
[development flag](#development-flag) is on. URLs must use HTTPS, with no
credentials or fragment.

## PostgreSQL roles

The Compose file creates these roles in its own PostgreSQL container (see
[Run in containers](#run-in-containers)). On any other server, create them by
hand.

Use a dedicated database and two separate login accounts. In the example,
`migrator` and `runtime` are existing login accounts. Neither account needs
superuser or role creation privileges. As the database operator, run this once
in the target database before the first migration (ADR-0060):

```sql
CREATE ROLE prozesswerk_owner NOLOGIN;
CREATE ROLE prozesswerk_app NOLOGIN;
CREATE ROLE prozesswerk_data NOLOGIN;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO prozesswerk_owner;
GRANT USAGE ON SCHEMA public TO prozesswerk_app, prozesswerk_data;
GRANT prozesswerk_owner TO migrator;
GRANT prozesswerk_app TO runtime;
```

Before migration `0014`, create `prozesswerk_data` and grant it schema usage. Do
not grant it to the runtime login. The runtime can write form values but cannot
read them. Only `prozesswerk_data` and the owner can read these rows.

To enable deliverable reads, provision a third login, `reader`. Grant it only
`GRANT prozesswerk_data TO reader;`. Supply its password to the server as
`PROZESSWERK_DB_READER_PASSWORD`. Without this setting, submissions still work
but requests that need form values return 503.

Roles apply to the PostgreSQL cluster. If the roles already exist, check their
memberships instead of creating them again. Do not grant the runtime login
ownership, schema creation rights or membership of the owner role. For databases
already at `0001` or `0002`, transfer the existing application tables and
`alembic_version` to `prozesswerk_owner` before the next migration.

Tell the engine where the database is:

- `PROZESSWERK_DB_HOST` (default `127.0.0.1`) and `PROZESSWERK_DB_PORT` (default
  `5432`).
- `PROZESSWERK_DB_NAME`: required.
- `PROZESSWERK_DB_OPTIONS`: connection options, for example `?sslmode=require`.
- `PROZESSWERK_DB_RUNTIME_PASSWORD`: the password of the login `runtime`,
  through the secret store. The application and bootstrap use this login.

To migrate, supply `PROZESSWERK_DB_MIGRATOR_PASSWORD` too, and run
`uv run --locked pwk_migrate`. It uses the login `migrator`.

If the logins have other names, or the server needs an address that these
variables cannot express, set `PROZESSWERK_DATABASE_URL` to a complete
SQLAlchemy URL with the `postgresql+psycopg` driver, and
`PROZESSWERK_DATA_DATABASE_URL` for the reader. They win over the variables
above. `deploy/compose.yaml` sets them itself. Never pass a URL as a command
argument or put it in `alembic.ini`.

## Run in containers

`deploy/compose.yaml` runs PostgreSQL, the roles, the migrations and the API
(ADR-0120). It builds only the engine image and pulls the PostgreSQL image. The
API is `api:8000` on the Compose network. It publishes no port. A deployment
adds a reverse proxy. For a complete stack with Werkbank, see
`docs/deployment.md` in the Werkbank repository.

Copy [`env.example`](../env.example) to `deploy/.env`, beside the Compose file,
and change every value marked `CHANGE`. The values in the example are public.
Whoever knows the signing key can sign in as anybody. Compose reads it from
there, so no paths are needed. Keep it private (mode 0600), because it holds
passwords and keys. Git ignores it. Run `docker compose` commands from
`deploy/`.

The image gets its version from git, and the build context has no `.git`. Export
`SETUPTOOLS_SCM_PRETEND_VERSION` with the version that
`uvx --with hatch-vcs --from hatch hatch version` prints in the checkout, before
you build. The Docker workflow does the same (ADR-0135).

Set these:

- `PROZESSWERK_DB_NAME`: the database.
- `PROZESSWERK_DB_ADMIN_PASSWORD`: the PostgreSQL superuser password. Only the
  container uses it.
- `PROZESSWERK_DB_MIGRATOR_PASSWORD`, `PROZESSWERK_DB_RUNTIME_PASSWORD` and
  `PROZESSWERK_DB_READER_PASSWORD`: one password for each login. Use only
  letters and digits, because they go into URLs and SQL.
- `PROZESSWERK_ORIGIN`: the exact public origin, for example
  `https://example.org`. Without the right origin, the engine refuses live
  updates. It refuses to start if the value is not an exact origin.
- `PROZESSWERK_SESSION_SIGNING_KEY`: a random key of at least 32 characters, for
  example from `openssl rand -hex 32`.
- `COMPOSE_PROFILES=database`: starts the PostgreSQL container.

Set these only when you use them:

- `PROZESSWERK_DB_HOST`: the name or address of another PostgreSQL server.
  Remove `COMPOSE_PROFILES=database` too, which starts the PostgreSQL container.
- `PROZESSWERK_DB_PORT`: the port of the server, in the container too. The
  default is `5432`.
- `PROZESSWERK_DB_OPTIONS`: options for the connection URL, for example
  `?sslmode=require`. Set it for a server on another machine, because the
  default permits an unencrypted connection.
- `PROZESSWERK_OIDC_ISSUER`, `PROZESSWERK_OIDC_CLIENT_ID`,
  `PROZESSWERK_OIDC_CLIENT_SECRET`, `PROZESSWERK_OIDC_ACTIVE_KEY` and
  `PROZESSWERK_OIDC_KEYS`: single sign-on, as in
  [Browser login](#browser-login-bearer-api-and-cli).
- `PROZESSWERK_WEBHOOKS_ACTIVE_KEY` and `PROZESSWERK_WEBHOOKS_KEYS`: webhooks
  (see [Encryption keys](#encryption-keys)).
- `PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST=1`: development only. It allows
  `PROZESSWERK_ORIGIN` to be `http://localhost` with a port. Do not set it where
  anyone outside your machine can reach the server (see the
  [development flag](#development-flag)).

Write JSON values in single quotes, for example
`PROZESSWERK_OIDC_KEYS='{"k1":"…"}'`. Generate each key with
`openssl rand -base64 32`.

A shell variable with the same name overrides `.env`. Unset any `PROZESSWERK_*`
variables in your shell before you start.

Local login is on. To turn it off, set `PROZESSWERK_LOCALAUTH_ENABLED=false`.
The other settings in [Browser login](#browser-login-bearer-api-and-cli) work
here too.

The proxy must replace `X-Forwarded-For` with the one address of the client. The
API believes this header from any peer, so never publish its port.

On another server, first create the database, the roles and the logins
`migrator`, `runtime` and `reader`, as in [PostgreSQL roles](#postgresql-roles).
In a container, `localhost` is the container itself, so use a name or address
that containers can reach. A change of server does not move any data.

The container creates the roles only when its data volume is empty. To change a
role's password later, run `ALTER ROLE` in the database and change the variable.
The superuser password cannot be changed this way: change it in the database and
in `.env` together.

To create the first administrator, run `pwk admin bootstrap NAME` in the `api`
container. The migration runs before the new API starts.

Every push and pull request runs the tests in the Check workflow. When a push to
`main` passes, the Docker workflow publishes its image as `madduck/prozesswerk`
on Docker Hub (ADR-0133). Other branches, pull requests and git tags publish no
image. Each image has the tags `sha-SHORTSHA` for its commit and `latest`.

You can start each workflow by hand: open it on GitHub, select "Run workflow"
and choose a branch or tag. Docker and PyPI refuse a commit that has not passed
Check. A Docker run by hand sets `latest` only for `main`. A Check run by hand
starts Docker and PyPI in the same way as a push.

## Publish to PyPI

When the Check workflow passes for a git tag whose name starts with `v`, the
PyPI workflow builds the package and uploads it to PyPI (ADR-0134). It runs
beside the Docker workflow and does not wait for it. The tag must be `v`
followed by the version that git derives (ADR-0135), or the job refuses to
publish. Pushes to branches and pull requests publish nothing. To publish by
hand, start the PyPI workflow and choose the tag.

The upload uses PyPI trusted publishing, so no token is stored. Before the first
tag, configure a trusted publisher on PyPI for owner `madduck`, repository
`prozesswerk`, workflow `pypi.yml` and environment `pypi`. Then restrict the
`pypi` environment in the repository settings to the branch `main` and the tags
`v*`. GitHub runs the automatic upload with `main` as its ref, so a rule that
allows only tags blocks it.

## Migrations

- Alembic. Downgrades exist for development and tests. Production is
  forward-only. A downgrade that would drop data refuses while that data exists.
  A production rollback is a restore from backup.
- A migration sets the application role's grants, including the absence of
  update and delete on the event, data and system log tables (ADR-0060).

## Backup and restore

- Planned: continuous WAL archiving to storage outside the database host, plus a
  daily base backup.
- Planned: a restore drill once a quarter: restore to a clean host, run the
  smoke test.
- After a restore, pending queue jobs are restored with the database.
  Notifications and webhooks that were sent after the backup point may be sent
  again. Receivers handle this through the event id, and email recipients may
  see a duplicate. This is the at-least-once rule (ADR-0023).
- Idempotency keys are restored with the database, so a retried request after
  the restore returns its original result where it still exists.

## Failure behaviour

Rows that mention the worker or email describe planned behaviour. No separate
worker exists yet. Webhooks are delivered by the server process.

| Failure                                      | Behaviour                                                                                                                                                        |
| -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| API process crashes                          | Stateless; clients retry, and idempotency keys make the retry safe (ADR-0045).                                                                                   |
| Worker crashes mid-job                       | PgQueuer's heartbeat requeues the job. Jobs re-read state before acting (data model, queue section).                                                             |
| Worker crashes during a service call         | An attempt with a start record and no outcome is an unknown outcome. The run parks for reconciliation (ADR-0042).                                                |
| Server down when a due date passes           | The step escalates or the vote closes soon after the next start. Answers after the due date are refused (ADR-0131).                                              |
| Database unavailable                         | Writes fail loudly and nothing is partially recorded, because every change is one transaction (ADR-0031).                                                        |
| Email relay unavailable                      | Notifications stay pending and retry under their policy.                                                                                                         |
| Webhook receiver unavailable                 | Transient failures are retried at one, five and thirty minutes. Then the outbox row records `failed` with its error class. Later events still go out (ADR-0094). |
| Database connection of an update socket lost | The server closes the socket with code `1012`. The client reconnects and reads its runs again (ADR-0072).                                                        |
| Engine token secret rotated early            | Tokens signed with the old secret stop working after at most 5 minutes.                                                                                          |

## Observability

Logs are structured JSON. They never contain secrets, bearer tokens, form values
or `Authorization` headers.

Metrics (planned; none are built yet):

- Queue depth, and age of the oldest waiting job.
- Job failures and retries, by job type.
- Parked runs, by park reason.
- Notifications pending and failed, by channel.
- Unknown outcomes open.
- Login failures and rate-limit hits.
- API request rate, latency and 5xx rate.

Alerts (planned; none are built yet):

- The oldest waiting job older than 10 minutes.
- No worker heartbeat for 2 minutes.
- Database unreachable.
- Any unknown outcome open for longer than one working day.
- Parked runs increasing over an hour.
- API 5xx rate above a small threshold for 5 minutes.

Endpoints:

- `GET /healthz` returns 200 while the API can serve requests. It does not
  depend on the database. Use it for liveness.
- `GET /readyz` returns 200 only when the runtime login can read the single
  expected migration revision. Otherwise it returns 503. Remove the instance
  from traffic and check database connectivity, grants and migrations.

Both endpoints are at the server root, require no credentials and return an
empty body. Migration `0011` grants read-only access to `alembic_version`.
Update `SCHEMA_HEAD` in `src/prozesswerk/db/engine.py` with every migration. The
integration test `test_server_revision_matches_alembic`
(`tests/integration/test_health.py`) fails when it differs from the Alembic
head. It runs in the full `uv run pytest`, not in pre-commit or `uv build`.

## Scheduled maintenance

Planned. The worker will run these jobs. No worker exists yet, and none of them
runs today:

- Delete idempotency keys older than `idempotency_retention` (default `PT24H`).
  Rows already carry `expires_at`, but nothing deletes them yet.
- Remove expired sessions, daily.

`CleanupConfig` sets only `idempotency_retention` today. The schedules are not
configurable yet. A change to the retention needs a server restart.

Planned. Run by an administrator, when wanted, through the CLI and API:

- Queue prune (ADR-0021).
- Notification prune (ADR-0050).
- System-log actions are never pruned by these jobs.

## Egress

Outbound calls will leave from the worker (planned). Network policy should also
block private and link-local ranges from the worker, as a second layer behind
the address checks in ADR-0023. Email goes only to the configured relay.

## Capacity

Expected volume is tens of runs and events a day (ADR-0025). A small virtual
machine and a small managed database are enough. No load test is planned.
Revisit the single-worker decision when volume grows, or when queue latency is
measured in production (see notes).

Each open update socket holds one database connection (ADR-0072). Allow for one
connection per open browser tab or `pwk runs watch` when you set the database
connection limit.

## Bootstrap

After migration, use the [database settings](#postgresql-roles) of the server.
If the audit log must identify the individual operator, set
`PROZESSWERK_DATABASE_URL` to the URL of a distinct login with `prozesswerk_app`
privileges. On the server, replace `jane` with the intended local username and
run:

```sh
uv run pwk admin bootstrap jane
```

Enter the password twice at the hidden prompts. The command refuses a password
shorter than the configured minimum before it connects to the database. On
success, the command prints the new user ID. It refuses to overwrite a local
account or create another administrator. If it reports a database error, check
the selected login, the migration version and the grants on `system_event`
before retrying.

Bootstrap does not enable local login.

## Browser login, bearer API and CLI

Run Uvicorn behind a TLS reverse proxy (ADR-0061). Supply the
[database settings](#postgresql-roles) and `PROZESSWERK_SESSION_SIGNING_KEY`
through the secret store. Use a random signing key of at least 32 bytes. Keep it
separate from the encryption key. Enable at least one login method. Sessions
last one week by default. To change the lifetime for both login methods, set
`PROZESSWERK_SESSION_TTL` to a positive duration, for example `PT8H` for eight
hours.

Set `PROZESSWERK_LOCALAUTH_ENABLED=true` to allow local accounts to sign in. In
each window of five minutes, the engine accepts 5 failed logins for one username
and 30 from one address. To change that, set `PROZESSWERK_LOCALAUTH_LIMITS` to a
JSON object with any of `per_username`, `per_ip` and `window`, for example
`{"per_ip":100,"window":"PT10M"}`.

Set `PROZESSWERK_LOCALAUTH_PASSWORD_MIN_LENGTH` to the shortest allowed new
local password. The default is 12, and the value may be from 1 to 4096. The
server refuses to start with any other value. The minimum applies to account
creation, password changes and administrator-set passwords. Set the same value
where `pwk admin bootstrap` runs, because it reads the variable on that host.
Changing the value does not invalidate existing passwords. Accounts keep their
passwords until their holders change them (ADR-0090).

To enable OIDC, set `PROZESSWERK_OIDC_ISSUER` and `PROZESSWERK_OIDC_CLIENT_ID`.
The browser sends the callback URL with each login (ADR-0104). Register the
exact public URL `https://example.org/api/v1/auth/callback` with the provider,
replacing the host. The provider sends codes only to registered URLs. Supply
`PROZESSWERK_OIDC_CLIENT_SECRET` through the secret store. Supply
`PROZESSWERK_OIDC_KEYS` as a secret JSON object that maps key IDs to
base64-encoded random 32-byte keys. With several keys, set
`PROZESSWERK_OIDC_ACTIVE_KEY` to the ID of the current one. If a value is not
valid base64 or does not decode to exactly 32 bytes, the server refuses to
start. Retain old keys until rotation finishes. The server discovers endpoints
on first use. Set `PROZESSWERK_OIDC_GROUPS_CLAIM` if the provider names its
groups claim differently; it defaults to `groups`. Restart it after endpoint
changes. An unsuccessful provider refresh ends the session, including when a
timeout leaves the result unknown; the server logs the cause at INFO with the
session id before it revokes. Sign in again. During a provider outage, use
`/api/v1/auth/login?all=1` if you have enabled local login.

For a trusted proxy on the same host, start the listener with:

```sh
uv run uvicorn prozesswerk.api.server:create_server --factory \
  --host 127.0.0.1 --port 8002 --no-access-log --forwarded-allow-ips 127.0.0.1
```

Only trust forwarded client addresses from the proxy. The API uses this address
for login rate limits. Strip query strings from proxy logs and never log cookies
or authorisation headers.

For a browser client on a sibling host, set `PROZESSWERK_BROWSER_ORIGINS` to a
JSON list of exact HTTPS origins, for example `["https://ui.example.org"]` for
an engine at `https://api.example.org`. Use lower-case host names. Include a
non-default port but omit the trailing slash. Choose only trusted hosts on the
same registrable domain. Remove each entry before you give up control of the
host.

For a UI on your own machine, set the [development flag](#development-flag) and
list its exact `http://localhost` origin, with its port if it has one, for
example `["http://localhost:5173"]`. Only `localhost` is accepted over HTTP.
`127.0.0.1` and other hosts are refused, even when listed. Never list a
localhost origin on a deployed server (ADR-0089, ADR-0095).

Each listed origin can read API responses with the user’s credentials, open
cookie-authenticated WebSockets and receive login redirects. Set
`credentials: "include"` on browser requests. Keep the `__Host-` cookies on the
engine host. Do not add a cookie domain or CORS headers at the proxy.

Set `PROZESSWERK_ORIGIN` to the engine’s own public origin, in the same form but
without a list. Browsers on that origin can then open cookie-authenticated
WebSockets. It grants no cross-origin access. Without both settings, the engine
sends no CORS headers, restricts login returns to local paths and rejects all
cookie-authenticated socket upgrades.

On the client, set the server origin in `config.toml` under the platform’s
`prozesswerk` configuration directory (`server = "https://example.org"`), set
`PROZESSWERK_SERVER`, or use `--server`. The flag overrides the environment,
which overrides the file.

Use HTTPS for deployed servers. The CLI accepts HTTP at `localhost` for
[local development](repository-setup.md#run-the-example-team).

Any command accepts `--verbose` (`-v`, repeat for more detail) to log each
request the CLI makes and, on failure, the exception behind it. The log never
shows tokens.

On a POSIX client:

```sh
export PROZESSWERK_SERVER=https://example.org
uv run pwk auth login --local jane
uv run pwk auth whoami
uv run pwk auth logout
```

To inspect privileged actions, sign in as an administrator and run
`uv run pwk system-events list --limit 50`. For another page, pass `--cursor`
with the previous response’s `next_cursor` value. Stop when that value is null.
Start again without a cursor to see newer entries.

To revoke another user’s open sessions, sign in as an administrator and run
`uv run pwk sessions revoke USER_ID --reason 'Lost device'`. Replace `USER_ID`
with the target UUID. The command prints the number revoked. For a retryable
operation, pass `--idempotency-key` with a unique value on the first call and
reuse it only for retries. Without the flag, each invocation gets a new key.
`PROZESSWERK_IDEMPOTENCY_RETENTION` sets the retention period (default `PT24H`).

To deactivate an account, run
`uv run pwk users deactivate USER_ID --reason 'Left the team'`. The command
refuses while the account holds waiting tasks. Reassign those tasks first
(ADR-0077).

To let a returning person sign in again, run
`uv run pwk users reactivate USER_ID`. Their earlier sessions stay ended, so
they sign in again to get a new session (ADR-0085).

To correct the display name of a local account, run
`uv run pwk users set-display-name USER_ID 'Name'`. The server trims the name,
which must have 1 to 255 characters and no control or format characters
(ADR-0086).

To set a local password as an administrator, run
`uv run pwk users set-password USER_ID`. The command prompts for the new
password twice. The server refuses a password shorter than the configured
minimum, and the command reports the HTTP 422 response. To change your own
password, add `--current` and answer the current password prompt first. The
account’s other sessions end, and your current session stays signed in
(ADR-0078).

For device login, run `uv run pwk auth login`. Open the displayed verification
URL and enter the code. Your provider must advertise a device authorisation
endpoint and allow the confidential client to use that grant. If it does not,
use local login where enabled. The loopback fallback is pending.

For local login, the client prompts for the password. Both flows store only the
engine refresh token. If a refresh response is lost, log in again instead of
retrying the previous token.

### Local development with OIDC

Use this option only for local development. Your identity provider must allow an
HTTP callback, and your browser must accept `Secure` cookies on plain HTTP for
`localhost`. Otherwise, use HTTPS as described above.

Set the provider and encryption key variables described above. With the example
team, the UI sends a callback through its development proxy on port 5174, so the
login cookie is set on the UI origin:

```sh
export PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST=1
```

Register `http://localhost:5174/api/v1/auth/callback` with your development
identity provider. Keep the issuer and provider endpoints on HTTPS. Start the
API, then open the UI at `http://localhost:5174`. Use `localhost`, not
`127.0.0.1`, in both places. If you start the API directly, bind it to
`127.0.0.1` and use its port in the URLs. The
[development flag](#development-flag) must be on for the HTTP callback.

### Local development with a mock provider

To try single sign-on without an identity provider, run
`uv run --locked pwk_sso` with the settings of the development database. The
script serves the engine on port 8003 with a mock provider, whose sign-in page
signs in as anybody. The start of `scripts/sso.py` has the commands. Never use
it with real data.

## Development flag

`PROZESSWERK_DEV_ALLOW_HTTP_LOCALHOST` is a development-only switch (ADR-0095).
It is on only when the variable holds `1`, `true`, `yes` or `on`, in any case.
Every other value, including an empty one, leaves it off. Do not set it on a
deployed server, and use it only with the engine bound to loopback.

When the flag is on, the engine accepts HTTP origins on host `localhost`, with
or without a port, if `PROZESSWERK_ORIGIN` or `PROZESSWERK_BROWSER_ORIGINS`
names the exact origin. With the flag off, the engine refuses to start with such
an origin. `127.0.0.1` stays refused either way.

When the flag is on, the engine also accepts an HTTP callback on host
`localhost` in a login request. The issuer and the provider endpoints stay on
HTTPS. Any other HTTP callback is refused either way (ADR-0104, ADR-0095). The
engine no longer reads a callback from its settings. A callback variable from
earlier versions has no effect.

Any local process that serves a listed `localhost` port receives the user’s
credentials for that origin. It can read API responses and open
cookie-authenticated sockets. Remove the origin, or turn the flag off, and
restart the engine to remove that access.

When the flag is on, a webhook target may also resolve to loopback: `localhost`,
`127.0.0.1` or `::1`. Private, link-local and other non-public addresses stay
refused. Deliveries still use HTTPS. A designer or administrator can then point
a webhook at a service on the same machine, such as a database or admin port.
The engine cannot tell what listens there, so use this only with a development
server.

## Decisions

- **Database.** PostgreSQL only, through SQLAlchemy (ADR-0053).
- **Availability and recovery.** 99.9% per month, RPO 5 minutes, RTO 30 minutes,
  managed failover (ADR-0055). The RPO sets the WAL archive timeout.
- **Encryption key.** From the deployment secret store. No cloud key service
  (ADR-0054).
- **Idempotency key retention.** Configurable, default 24 hours.
- **Session cleanup.** Planned: daily, in the worker.
- **Cleanup schedules.** Planned as settings in `CleanupConfig`. Only the
  idempotency retention is a setting today.
