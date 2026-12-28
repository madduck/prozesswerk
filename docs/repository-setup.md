# Repository setup

Install `uv`. The engine supports Python 3.11 or later. Development uses the
version in `.python-version`, which `uv` picks up, because branch coverage
differs between Python versions. Keep `deploy/Containerfile` on the same
version, so that the tests run on what is deployed. After that file changes, run
the first command again and restart a running API. From the repository root,
run:

```sh
uv sync --locked
uv run pre-commit run --all-files
```

## Run the example team

Use this setup only for local development. Compose starts PostgreSQL 17 and runs
the migrations. From the repository root, with `podman compose` or, if you use
Docker, `docker compose`, run:

```sh
podman compose -f deploy/compose.dev.yaml up -d
uv run --locked python -m scripts.db seed
```

Compose creates the
[`prozesswerk_dev` database](decisions/0069-local-development-database.md) on
`127.0.0.1:15433`, with separate migration, runtime and data reader accounts. It
reads the passwords from the environment: `PROZESSWERK_DB_ADMIN_PASSWORD` for
the superuser, `PROZESSWERK_DB_MIGRATOR_PASSWORD`,
`PROZESSWERK_DB_RUNTIME_PASSWORD` and `PROZESSWERK_DB_READER_PASSWORD`. An unset
password falls back as described in `deploy/compose.dev.yaml`, and Compose
prints a warning. Without any of them, every password is `changeme`. Nothing is
written to disk.

Roles and the superuser password are set only when the data volume is first
created. Changing a password later needs `down -v` (see below). `seed`
bootstraps `admin`, creates eight local accounts and the example team through
the API, deploys [team sign-off](../examples/team-signoff/README.md) and creates
runs in four states: waiting at draft, waiting at sign-off, half joined and
completed. It stops if an administrator already exists.

The database script never starts the API. In a separate shell, run:

```sh
set -a; . ./.env.local; . ./deploy/dev-server.env; set +a
uv run --locked fastapi dev --port 8002
```

Source `.env.local` for
[OpenID Connect](operations.md#local-development-with-oidc) sign-in, and leave
out that line and `.env.local` if you use local accounts only.
`deploy/dev-server.env` comes last, so the database and local login settings
win. `fastapi dev` reloads when files change and listens on `127.0.0.1`.

To sign in as `jane` with the CLI, run:

```sh
export PROZESSWERK_SERVER=http://localhost:8002
uv run --locked pwk auth login --local jane
uv run --locked pwk auth whoami
```

Enter the password from `PROZESSWERK_DB_SEED_PASSWORD` when prompted (default
`changeme`). All eight local accounts share it. Use `jane` to start a run. Use
`mary` or `ben`, then `joe` and `alice`, then `emily`. Use `auditor` to verify
the history. Never use real data or reuse this password.

Run the UI separately from its own checkout. Its development server proxies
`/api/v1/` to the API, so the browser sees one origin and can use secure
cookies. In the Werkbank checkout (`../werkbank`), run
`PROZESSWERK_URL=http://127.0.0.1:8002 PUBLIC_AUTH_LOCAL=true npm run dev -- --host localhost --port 5174 --strictPort`,
then open `http://localhost:5174`.

Stop the database with `podman compose -f deploy/compose.dev.yaml down`. Its
data is kept, and `up -d` starts it again. To discard all development data, run
`down -v`. Then start it again and run `seed`. Use the same procedure if setup
failed partway through.

## Run with the FastAPI CLI

Set `PROZESSWERK_DATABASE_URL` and the other
[server variables](operations.md#browser-login-bearer-api-and-cli) before you
start the server. The example team's `deploy/dev-server.env` sets them. For
another migrated PostgreSQL database, set `PROZESSWERK_DATABASE_URL` to its
runtime URL, with the `postgresql+psycopg://` prefix. From the repository root,
use one of these commands:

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

If the container engine's socket is the default Docker socket, run:

```sh
uv run pytest --cov-fail-under=100
```

Otherwise, set `DOCKER_HOST` to its socket. If the engine cannot run the
testcontainers clean-up container (Ryuk), turn it off too:

```sh
DOCKER_HOST="unix:///path/to/engine.sock" \
  TESTCONTAINERS_RYUK_DISABLED=true \
  uv run pytest --cov-fail-under=100
```

The fixture removes its container on normal exit.

Ryuk removes a run's containers when the test process exits, even if the process
was killed. Without it, a killed run can leave its container behind. Find such a
container with `docker ps --filter label=org.testcontainers=true` and remove it
with `docker rm -f ID`.

### Use the development database server

If you cannot start containers, run the tests on the development server instead.
Run this from the repository root:

```sh
PROZESSWERK_TEST_DATABASE_URL="postgresql+psycopg://postgres:${PROZESSWERK_DB_ADMIN_PASSWORD:-changeme}@127.0.0.1:15433/postgres" \
  uv run pytest --cov-fail-under=100
```

The URL must name a superuser. The tests also log in as the `runtime`,
`migrator` and `reader` roles. Set only `PROZESSWERK_DB_ADMIN_PASSWORD`, or
nothing, so that every role shares the superuser's password. Each run creates
its own databases and does not touch `prozesswerk_dev`. It also removes
databases left by runs that crashed. Do not set this variable in CI.

### Sandboxed agents

An agent working in a sandbox most likely cannot control the container engine's
service, and must not try to. Do not start, stop or restart it. If its socket
exists, use it. If it does not, use the development database server as described
above.

Before committing, follow the [contributor instructions](../AGENTS.md) and
[review the README](testing.md#readme-review). See [operations](operations.md)
for server configuration and migrations.
