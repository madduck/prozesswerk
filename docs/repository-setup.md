# Repository setup

Install `uv` and use Python 3.11 or later. From the repository root, run:

```sh
uv sync --locked
uv run pre-commit run --all-files
```

## Run the example team

Use this setup only for local development on Linux. It needs rootless Podman,
its user socket and the PostgreSQL 17 image. Keep the socket private. From one
checkout, run:

```sh
systemctl --user start podman.socket
podman pull docker.io/library/postgres:17
./dev start
```

Skip the pull if you already have the image. Podman runs PostgreSQL on
`127.0.0.1:15433`. The launcher creates the
[`prozesswerk_dev` database](decisions/0069-local-development-database.md). It
creates separate migration, runtime and data reader accounts, runs the
migrations and starts Uvicorn in the foreground on `127.0.0.1:8001`. Keep both
ports free. The launcher passes `PROZESSWERK_FEDERATION` and
`PROZESSWERK_FEDERATION__*` to Uvicorn only. It ignores other inherited
`PROZESSWERK_` settings. See
[local development with OIDC](operations.md#local-development-with-oidc) to set
up browser login with an identity provider.

In another terminal, wait until the API is ready. Seed an empty database once:

```sh
./dev status
./dev seed
```

The installer bootstraps `admin`, creates the team through the API and deploys
[team sign-off](../examples/team-signoff/README.md). To sign in as `jane` with
the CLI, run:

```sh
export PROZESSWERK_SERVER=http://localhost:8001
uv run pwk auth login --local jane
uv run pwk auth whoami
```

Enter the password from `.dev/password` when prompted. All eight local accounts
share this random password. Use `jane` to start a run. Use `mary` or `ben`, then
`joe` and `alice`, then `emily`. Use `auditor` to verify the history. Never use
real data or reuse this password. Keep `.dev/` private. It contains credentials
and the container ID.

To fill the team with runs in four states (waiting at draft, waiting at
sign-off, half joined, completed), run `./dev scenarios` after the seed. It
signs in as each person and uses the public API. It does nothing if runs already
exist.

Run the UI separately. Proxy `/api/v1/` from its HTTPS development server to
`http://127.0.0.1:8001` so the browser can use secure cookies.

Use `./dev stop` to stop both processes. `./dev start` reuses the database.
Ctrl+C stops only the foreground server. To discard all development data, run
`./dev stop`, then `./dev reset` and type `reset` to confirm. This removes the
container and its volume, generates new credentials and starts an empty
installation. Run `./dev seed` again. Use the same procedure if setup failed
partway through.

If your development container still uses the `postgres` database, the launcher
will not rename it. Back up any data you want to keep. To replace the old
installation with `prozesswerk_dev`, follow the reset and seed steps above.

## Run with the FastAPI CLI

If you already have a migrated PostgreSQL database, set
`PROZESSWERK_DATABASE_URL` to its runtime URL. Use the `postgresql+psycopg://`
prefix. Set the other
[server variables](operations.md#browser-login-bearer-api-and-cli) before you
start the server. From the repository root, use one of these commands:

```sh
uv run --with fastapi-cli fastapi dev
uv run --with fastapi-cli fastapi run --host 127.0.0.1
```

Both commands load `app.py`. Use `dev` to reload when files change. If the
FastAPI CLI is already installed in your environment, run `fastapi dev` or
`fastapi run --host 127.0.0.1` directly. Without `--host`, `fastapi run` listens
on all interfaces. If the app cannot read or validate a setting, it exits
without printing the input values.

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

### Sandboxed agents

An agent working in a sandbox most likely cannot control systemd or the Podman
service, and must not try to. Do not run `systemctl`. If the user socket exists,
use it. If it does not, tell the user and ask whether to retry the socket, wait
for it, or skip the database tests.

Before committing, follow the [contributor instructions](../AGENTS.md) and
[review the README](testing.md#readme-review). See [operations](operations.md)
for server configuration and migrations.
