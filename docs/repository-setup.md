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

`uv sync` also installs commands for work on a checkout: `pwk_migrate`,
`pwk_db`, `pwk_run_tests`, `pwk_check_stories` and `pwk_sso`. They run the files
in `scripts/`, which the published package does not contain, so they do not work
in an installation from PyPI or in the engine image.

## Run the example team

Use this setup only for local development. All settings are in
[`env.example`](../env.example), which works unchanged. From the repository
root, load it, start PostgreSQL 17, create the tables and add example data:

```sh
set -a; . ./env.example; set +a
podman-compose -f deploy/compose.dev.yaml up -d
uv run --locked pwk_migrate
uv run --locked pwk_db seed
```

With Docker, use `docker compose` instead of `podman-compose`. To use other
settings, copy `env.example` to `.env`, which Git ignores, and load that file.

Compose creates the
[`prozesswerk_dev` database](decisions/0069-local-development-database.md) on
`127.0.0.1:15433`, with separate migration, runtime and data reader accounts,
but no tables. If a password is not set, Compose uses a fallback, and the `warn`
service prints a warning
(`podman-compose -f deploy/compose.dev.yaml logs warn`).

PostgreSQL stores the passwords only when the data volume is first created.
Changing a password later needs `down -v` (see below).

`pwk_migrate` runs all missing migrations, as the login `migrator`. Run it again
after each new migration. It works on any server that `PROZESSWERK_DATABASE_URL`
names.

`pwk_db seed` runs three actions, which you can also run one at a time:

- `users` creates the administrator `admin`, seven other local accounts and
  their groups. It stops if an administrator already exists.
- `examples` deploys every process in [`examples/`](../examples). A later call
  deploys only those that changed.
- `scenarios` starts four runs of
  [team sign-off](../examples/team-signoff/README.md): waiting at draft, waiting
  at sign-off, half joined and completed.

It refuses a database on another machine. In a separate shell, start the API:

```sh
set -a; . ./.env.local; . ./env.example; set +a
uv run --locked fastapi dev --port 8002
```

Put your settings for
[OpenID Connect](operations.md#local-development-with-oidc) sign-in in
`.env.local`. Leave out that file if you use local accounts only. `env.example`
comes last, so the database and local login settings win. `fastapi dev` reloads
when files change and listens on `127.0.0.1`.

To sign in as `jane` with the CLI, run:

```sh
export PROZESSWERK_SERVER=http://localhost:8002
uv run --locked pwk auth login --local jane
uv run --locked pwk auth whoami
```

Enter the password from `PROZESSWERK_DB_SEED_PASSWORD` when prompted (default
`changeme1234`). All eight local accounts share it. Use `jane` to start a run.
Use `mary` or `ben`, then `joe` and `alice`, then `emily`. Use `auditor` to
verify the history. Never use real data or reuse this password.

Run the UI separately from its own checkout. Its development server proxies
`/api/v1/` to the API, so the browser sees one origin and can use secure
cookies. In the Werkbank checkout (`../werkbank`), run
`PROZESSWERK_URL=http://127.0.0.1:8002 PUBLIC_AUTH_LOCAL=true npm run dev -- --host localhost --port 5174 --strictPort`,
then open `http://localhost:5174`.

Stop the database with `podman-compose -f deploy/compose.dev.yaml down`. Its
data is kept, and `up -d` starts it again. To discard all development data, run
`down -v`. Then start it again, migrate and run `seed`. Use the same procedure
if setup failed partway through.

## Run with the FastAPI CLI

Set `PROZESSWERK_DATABASE_URL` and the other
[server variables](operations.md#browser-login-bearer-api-and-cli) before you
start the server. The example team's `env.example` sets them. For another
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

Start the development server and load `env.example`, as for the
[example team](#run-the-example-team). It needs no migration and no example
data. Then run:

```sh
uv run --locked pwk_run_tests --cov-fail-under=100
```

The script creates a database for the current branch, runs all migrations,
passes its arguments to pytest and drops the database. It does not touch
`prozesswerk_dev`. Different branches can run at the same time. A second run of
the same branch refuses to start. If a run is killed, the next run of that
branch removes its databases.

The tests also log in as `runtime`, `migrator` and `reader`, so all four
passwords of the server must be the same, as they are in `env.example`.

### Run the tests in a container

CI uses a container for each run instead. `uv run pytest` does this when
`PROZESSWERK_TEST_DATABASE_URL` is not set.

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

### Sandboxed agents

An agent working in a sandbox most likely cannot control the container engine's
service, and must not try to. Do not start, stop or restart it. Use the
development server as described above.

Before committing, follow the [contributor instructions](../AGENTS.md) and
[review the README](testing.md#readme-review). See [operations](operations.md)
for server configuration and migrations.
