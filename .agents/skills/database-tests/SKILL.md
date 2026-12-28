---
name: database-tests
description:
  Run the prozesswerk PostgreSQL database tests. Use when pytest runs tests that
  use the postgres fixture, when a test fails with "Cannot start PostgreSQL",
  when the container engine or its socket is unclear, or when a database test
  run must share a host with other runs.
---

# Run database tests

The database fixture in `tests/conftest.py` starts PostgreSQL 17 with
testcontainers, or uses an existing server named by
`PROZESSWERK_TEST_DATABASE_URL`. The container listens on a Unix socket in
`$XDG_RUNTIME_DIR/pwk`, a directory bind-mounted into the sandbox. Each run gets
its own subdirectory. No host port is published. The full rules are in
[repository setup](../../../docs/repository-setup.md#run-the-tests) and
[testing](../../../docs/testing.md#integration). This skill gives the steps.

## Sandbox rule

You most likely run in a sandbox. In a sandbox you cannot control the container
engine's service, and you must not try. Do not start, stop or restart it, or its
socket service.

## 1. Check the engine

```sh
docker info --format '{{.ServerVersion}}'
```

If this prints a version, go to step 2. If it fails, or the socket does not
exist, go to step 1a. Do not ask the user to start the engine.

## 1a. Use the development database server

This is the default in a sandbox without a working engine. The server on port
15433 is the agent's own development database (`deploy/compose.dev.yaml`). Its
superuser password is `PROZESSWERK_DB_ADMIN_PASSWORD`, default `changeme`. Build
the URL in the shell, so the password is never printed:

```sh
export PROZESSWERK_TEST_DATABASE_URL="postgresql+psycopg://postgres:${PROZESSWERK_DB_ADMIN_PASSWORD:-changeme}@127.0.0.1:15433/postgres"
uv run pytest --cov-fail-under=100
```

Do not `echo`, `set -x` or log the variable. Then skip steps 2 to 4, which apply
only to containers. The fixture creates and drops its own `prozesswerk_test_*`
databases and leaves `prozesswerk_dev` alone. If port 15433 refuses connections,
or the password is rejected, tell the user and report the tests as not run. A
rejected password usually means the data volume was made with other passwords.
The user recreates it with `down -v`; do not do that yourself.

## 2. Check the image

```sh
docker image inspect docker.io/library/postgres:17 --format '{{.Id}}'
```

If the image is missing, ask before you pull it. A pull needs network access to
docker.io, which `AGENTS.md` does not allow without approval.

## 3. Run the suite

```sh
export TESTCONTAINERS_RYUK_DISABLED=true
uv run pytest --cov-fail-under=100
```

Set `DOCKER_HOST` first if the engine's socket is not the default one. Several
sessions can run this at once. Each run gets its own socket directory.

For one file, add `--no-cov`, because the coverage floor applies to the whole
suite:

```sh
uv run pytest tests/integration/test_pgqueuer.py --no-cov
```

Ryuk is the testcontainers clean-up container. Some engines cannot run it, so
the setting above turns it off. The fixture removes its own container on normal
exit. A killed run can leave one behind; see step 4.

## 4. Clean up after an interrupted run

List the testcontainers containers:

```sh
docker ps --filter label=org.testcontainers=true \
  --format '{{.ID}} {{.Names}} {{.CreatedAt}}'
```

Remove only a container that matches your own run, by its creation time and ID:

```sh
docker rm -f CONTAINER_ID
```

Do not remove a container created minutes ago without checking, because another
live run may own it. Do not stop a container you did not start. Port 15433
belongs to the development database (`deploy/compose.dev.yaml`).

## Failure reference

| Message                                                 | Cause                                                       | Action                                     |
| ------------------------------------------------------- | ----------------------------------------------------------- | ------------------------------------------ |
| Socket missing, or `docker info` fails                  | Engine not running, or `DOCKER_HOST` wrong                  | Step 1a: use port 15433                    |
| `Cannot start PostgreSQL` with a socket error           | Wrong `DOCKER_HOST`, or the socket is gone                  | Step 1a                                    |
| Pull or image error                                     | Image missing, and no network                               | Step 2                                     |
| Bind mount error (`statfs … no such file or directory`) | The engine cannot see `$XDG_RUNTIME_DIR/pwk`                | Tell the user and ask: retry, wait or skip |
| `Unix-domain socket path … is too long`                 | The checkout path is too deep for a socket path (107 bytes) | Tell the user and ask                      |
| `Failed to connect to user scope bus`                   | No systemd user session                                     | Sandbox rule: ask the user                 |

## Limits

- `$XDG_RUNTIME_DIR/pwk` must be read-write in the sandbox and visible to the
  container engine at the same path. Check with a write probe before a long run.
- A socket path is limited to 107 bytes. The run directory name is short, so
  this only matters if `XDG_RUNTIME_DIR` is unusually long.
- `/tmp` is not shared with the container engine, so the fixture does not use
  it.
