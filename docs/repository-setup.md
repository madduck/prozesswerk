# Repository setup

Install `uv` and use Python 3.11 or later. From the repository root, run:

```sh
uv sync --locked
uv run pre-commit run --all-files
```

## Run the example team

Use this setup only for local development on Linux. It needs rootless Podman,
its user socket and the PostgreSQL 17 image. Keep the socket private. From the
repository root, run:

```sh
systemctl --user start podman.socket
podman pull docker.io/library/postgres:17
uv run --locked python -m scripts.db init
uv run --locked python -m scripts.db seed
```

Skip the pull if you already have the image. `init` starts PostgreSQL 17 in
Podman on `127.0.0.1:15433` and creates the
[`prozesswerk_dev` database](decisions/0069-local-development-database.md) with
separate migration, runtime and data reader accounts. It runs the migrations and
writes `.dev/server.env`, the settings the API needs. `seed` bootstraps `admin`,
creates eight local accounts and the example team through the API, deploys
[team sign-off](../examples/team-signoff/README.md) and creates runs in four
states: waiting at draft, waiting at sign-off, half joined and completed. It
stops if an administrator already exists.

The database script never starts the API. In a separate shell, run:

```sh
set -a; . ./.env.local; . ./.dev/server.env; set +a
export PROZESSWERK_FEDERATION__PROVIDER__CALLBACK=http://localhost:5174/api/v1/auth/callback
uv run --locked fastapi dev --port 8002
```

Source `.env.local` for
[OpenID Connect](operations.md#local-development-with-oidc) sign-in, and leave
out that line and `.env.local` if you use local accounts only. `.dev/server.env`
comes last, so the database and local login settings win. `fastapi dev` reloads
when files change and listens on `127.0.0.1`.

To sign in as `jane` with the CLI, run:

```sh
export PROZESSWERK_SERVER=http://localhost:8002
uv run --locked pwk auth login --local jane
uv run --locked pwk auth whoami
```

Enter the password from `.dev/password` when prompted. All eight local accounts
share this random password. Use `jane` to start a run. Use `mary` or `ben`, then
`joe` and `alice`, then `emily`. Use `auditor` to verify the history. Never use
real data or reuse this password. Keep `.dev/` private. It contains credentials
and the container ID.

Run the UI separately from its own checkout. Its development server proxies
`/api/v1/` to the API, so the browser sees one origin and can use secure
cookies. In the Werkbank checkout (`../werkbank`), run
`PROZESSWERK_URL=http://127.0.0.1:8002 PUBLIC_AUTH_LOCAL=true npm run dev -- --host localhost --port 5174 --strictPort`,
then open `http://localhost:5174`.

Use `uv run --locked python -m scripts.db stop` to stop the container. `start`
starts it again with its data. To discard all development data, run `reset` and
type `reset` to confirm. This removes the container and its volume and deletes
`.dev/server.env`. Then run `init` and `seed` again. Use the same procedure if
setup failed partway through.

## Run with the FastAPI CLI

Set `PROZESSWERK_DATABASE_URL` and the other
[server variables](operations.md#browser-login-bearer-api-and-cli) before you
start the server. The example team's `.dev/server.env` sets them. For another
migrated PostgreSQL database, set `PROZESSWERK_DATABASE_URL` to its runtime URL,
with the `postgresql+psycopg://` prefix. From the repository root, use one of
these commands:

```sh
uv run --locked fastapi dev --port 8002
uv run --locked fastapi run --host 127.0.0.1 --port 8002
```

Both load `app.py`. `dev` reloads when files change. Without `--host`,
`fastapi run` listens on all interfaces, so pass `--host 127.0.0.1` unless you
need more. If the app cannot read or validate a setting, it exits without
printing the input values.

## Run the tests

Testcontainers needs a Docker-compatible API and the PostgreSQL 17 image
`docker.io/library/postgres:17`. The database fixture listens on a Unix socket
in `$XDG_RUNTIME_DIR/pwk`, which must be bind-mounted into the sandbox at the
same path. Each run gets its own subdirectory, so no host port is published and
runs do not compete for one. A socket path is limited to 107 bytes.

If the container API uses the default Docker socket, run:

```sh
uv run pytest --cov-fail-under=100
```

For rootless Podman, with the user socket already running, run:

```sh
DOCKER_HOST="unix://${XDG_RUNTIME_DIR}/podman/podman.sock" \
  TESTCONTAINERS_RYUK_DISABLED=true \
  uv run pytest --cov-fail-under=100
```

Keep the socket private to your user. The fixture removes the container on
normal exit.

Ryuk is the testcontainers cleanup container. It removes a run's containers when
the test process exits, even if the process was killed. Rootless Podman cannot
start it here, so the setting above turns it off. Without Ryuk, a killed run can
leave its container behind. Find it with
`podman --remote --url "$DOCKER_HOST" ps --filter label=org.testcontainers=true`
and remove it with `podman --remote --url "$DOCKER_HOST" rm -f ID`.

### Use the development database server

If you cannot start containers, run the tests on the development server instead.
Run this from the repository root:

```sh
PROZESSWERK_TEST_DATABASE_URL="postgresql+psycopg://postgres:$(cat .dev/postgres)@127.0.0.1:15433/postgres" \
  uv run pytest --cov-fail-under=100
```

The URL must name a superuser. The `runtime`, `migrator` and `reader` roles must
have the same password, as `scripts.db init` sets them up. Each run creates its
own databases and does not touch `prozesswerk_dev`. It also removes databases
left by runs that crashed. Do not set this variable in CI.

### Sandboxed agents

An agent working in a sandbox most likely cannot control systemd or the Podman
service, and must not try to. Do not run `systemctl`. If the user socket exists,
use it. If it does not, use the development database server as described above.

Before committing, follow the [contributor instructions](../AGENTS.md) and
[review the README](testing.md#readme-review). See [operations](operations.md)
for server configuration and migrations.
