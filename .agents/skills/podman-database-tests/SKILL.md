---
name: podman-database-tests
description:
  Run the prozesswerk PostgreSQL database tests with rootless Podman. Use when
  pytest runs tests that use the postgres fixture, when a test fails with
  "Cannot start PostgreSQL", when the Podman socket or Ryuk setup is unclear, or
  when a database test run must share a host with other runs.
---

# Run database tests with Podman

The database fixture in `tests/conftest.py` starts PostgreSQL 17 with
testcontainers. The server listens on a Unix socket in `$XDG_RUNTIME_DIR/pwk`, a
directory bind-mounted into the sandbox. Each run gets its own subdirectory. No
host port is published. The full rules are in
[repository setup](../../../docs/repository-setup.md#run-the-tests) and
[testing](../../../docs/testing.md#integration). This skill gives the steps.

Use `podman --remote --url …` for every Podman command. The plain `podman`
command failed on the development host with "no such file or directory", while
the remote form worked. `scripts/db.py` also uses the remote form.

## Sandbox rule

You most likely run in a sandbox. In a sandbox you cannot control systemd or the
Podman service, and you must not try. Do not run `systemctl`,
`podman system service`, or anything else that starts, stops or restarts a
service.

## 1. Check the socket

If `$XDG_RUNTIME_DIR/podman/podman.sock` does not exist, go to step 1a. Do not
ask the user to start Podman. If it exists, run:

```sh
export DOCKER_HOST="unix:///run/user/$(id -u)/podman/podman.sock"
podman --remote --url "$DOCKER_HOST" info --format '{{.Host.Security.Rootless}}'
```

Expect `true`. If the command fails, go to step 1a.

## 1a. Use the development database server

This is the default in a sandbox without a working socket. The server on port
15433 is the agent's own development database (`scripts.db`). Run from the
repository checkout, or from a worktree: the password file lives in the primary
checkout, which a worktree does not have. Build the URL in the shell, so the
password is never printed:

```sh
REPO=$(git worktree list --porcelain | sed -n 's/^worktree //p' | head -1)
export PROZESSWERK_TEST_DATABASE_URL="postgresql+psycopg://postgres:$(tr -d '\n' < "$REPO/.dev/postgres")@127.0.0.1:15433/postgres"
uv run pytest --cov-fail-under=100
```

Do not `echo`, `set -x` or log the variable. Then skip steps 2 to 4, which apply
only to containers. The fixture creates and drops its own `prozesswerk_test_*`
databases and leaves `prozesswerk_dev` alone. If `.dev/postgres` is missing or
port 15433 refuses connections, tell the user and report the tests as not run.

## 2. Check the image

```sh
podman --remote --url "$DOCKER_HOST" images docker.io/library/postgres:17
```

If the image is missing, ask before you pull it. A pull needs network access to
docker.io, which `AGENTS.md` does not allow without approval.

## 3. Run the suite

```sh
export DOCKER_HOST="unix:///run/user/$(id -u)/podman/podman.sock"
export TESTCONTAINERS_RYUK_DISABLED=true
uv run pytest --cov-fail-under=100
```

Several sessions can run this at once. Each run gets its own socket directory.

For one file, add `--no-cov`, because the coverage floor applies to the whole
suite:

```sh
uv run pytest tests/integration/test_pgqueuer.py --no-cov
```

Ryuk is the testcontainers cleanup container. Rootless Podman cannot start it,
so the setting above turns it off. The fixture removes its own container on
normal exit. A killed run can leave one behind; see step 4.

## 4. Clean up after an interrupted run

List the testcontainers containers:

```sh
podman --remote --url "$DOCKER_HOST" ps \
  --filter label=org.testcontainers=true \
  --format '{{.ID}} {{.Names}} {{.Created}}'
```

Remove only a container that matches your own run, by its creation time and ID:

```sh
podman --remote --url "$DOCKER_HOST" rm -f CONTAINER_ID
```

Do not remove a container created minutes ago without checking, because another
live run may own it. Do not stop a container you did not start. Port 15433
belongs to the development database (`scripts.db`).

## Failure reference

| Message                                                 | Cause                                                       | Action                                     |
| ------------------------------------------------------- | ----------------------------------------------------------- | ------------------------------------------ |
| Socket missing, or `podman --remote info` fails         | Podman service not running                                  | Step 1a: use port 15433                    |
| `Cannot start PostgreSQL` with a socket error           | Wrong `DOCKER_HOST`, or the socket is gone                  | Step 1a                                    |
| Pull or image error                                     | Image missing, and no network                               | Step 2                                     |
| Bind mount error (`statfs … no such file or directory`) | Podman cannot see `$XDG_RUNTIME_DIR/pwk`                    | Tell the user and ask: retry, wait or skip |
| `Unix-domain socket path … is too long`                 | The checkout path is too deep for a socket path (107 bytes) | Tell the user and ask                      |
| `Failed to connect to user scope bus`                   | No systemd user session                                     | Sandbox rule: ask the user                 |

## Limits

- `$XDG_RUNTIME_DIR/pwk` must be read-write in the sandbox and visible to the
  Podman host at the same path. Check with a write probe before a long run.
- A socket path is limited to 107 bytes. The run directory name is short, so
  this only matters if `XDG_RUNTIME_DIR` is unusually long.
- `/tmp` is not shared with the Podman host, so the fixture does not use it.
