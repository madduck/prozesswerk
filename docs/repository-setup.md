# Repository setup

Install `uv` and use Python 3.11 or later. From the repository root, run:

```sh
uv sync --locked
uv run pre-commit run --all-files
```

## Run the tests

Testcontainers needs a Docker-compatible API and the PostgreSQL 17 image
`docker.io/library/postgres:17`. The database fixture uses `127.0.0.1:15432`.
Keep that port free. Run one database suite at a time per host.

If the container API uses the default Docker socket, run:

```sh
uv run pytest --cov-fail-under=100
```

For rootless Podman on Linux with a systemd user session, run:

```sh
systemctl --user start podman.socket
DOCKER_HOST="unix://${XDG_RUNTIME_DIR}/podman/podman.sock" \
  TESTCONTAINERS_RYUK_DISABLED=true \
  uv run pytest --cov-fail-under=100
```

Keep the socket private to your user. The fixture removes the container on
normal exit. With the Ryuk cleanup service disabled, an interrupted test can
leave a container behind.

Before committing, follow the [contributor instructions](../AGENTS.md) and
[review the README](testing.md#readme-review). See [operations](operations.md)
for server configuration and migrations.
