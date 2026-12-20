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
testcontainers. It binds `127.0.0.1:15432`. The full rules are in
[repository setup](../../../docs/repository-setup.md#run-the-tests) and
[testing](../../../docs/testing.md#integration). This skill gives the steps.

Use `podman --remote --url …` for every Podman command. The plain `podman`
command failed on the development host with "no such file or directory", while
the remote form worked. `scripts/dev.py` also uses the remote form.

## 1. Check the socket

```sh
export DOCKER_HOST="unix:///run/user/$(id -u)/podman/podman.sock"
podman --remote --url "$DOCKER_HOST" info --format '{{.Host.Security.Rootless}}'
```

Expect `true`. If the socket is missing, run
`systemctl --user start podman.socket`. That needs a user session bus. If it
fails with "Failed to connect to user scope bus", stop and ask the user to start
the socket from their session. Do not start `podman system service` as a
workaround. It did not produce a working socket on the development host.

## 2. Check the image

```sh
podman --remote --url "$DOCKER_HOST" images docker.io/library/postgres:17
```

If the image is missing, ask before you pull it. A pull needs network access to
docker.io, which `AGENTS.md` does not allow without approval.

## 3. Check port 15432

```sh
ss -ltn | rg ':15432\b'
```

If the port is taken, another session is probably using it. Do not wait, retry
in a loop, or stop its container. Ask the user whether to wait for that run or
skip the database tests and report them as not run. To help the user decide,
find the owner:

```sh
podman --remote --url "$DOCKER_HOST" ps \
  --filter label=org.testcontainers=true \
  --format '{{.ID}} {{.Names}} {{.Created}}'
```

Do not stop a container you did not start. Port 15433 belongs to the development
database (`./dev`). Keep it out of test runs.

## 4. Run the suite

Run one database suite at a time per host. Take the lock without waiting. If the
lock is held, do not block; ask the user whether to wait or skip (see step 3):

```sh
export DOCKER_HOST="unix:///run/user/$(id -u)/podman/podman.sock"
export TESTCONTAINERS_RYUK_DISABLED=true
flock -n /tmp/prozesswerk-db-tests.lock uv run pytest --cov-fail-under=100
```

The lock only helps runs that take it. Sessions that skip it can still collide
on port 15432.

For one file, add `--no-cov`, because the coverage floor applies to the whole
suite:

```sh
flock -n /tmp/prozesswerk-db-tests.lock \
  uv run pytest tests/integration/test_pgqueuer.py --no-cov
```

Ryuk is disabled, so the fixture is the only thing that removes its container.
An interrupted run can leave one behind.

## 5. Clean up after an interrupted run

List the testcontainers containers with the command in step 3. Remove only a
container that matches your own run, by its creation time and ID:

```sh
podman --remote --url "$DOCKER_HOST" rm -f CONTAINER_ID
```

Do not remove a container created minutes ago without checking, because another
live run may own it.

## Failure reference

| Message                                                                 | Cause                                     | Action                           |
| ----------------------------------------------------------------------- | ----------------------------------------- | -------------------------------- |
| `rootlessport listen tcp 127.0.0.1:15432: bind: address already in use` | Another run holds the port                | Step 3                           |
| `Cannot start PostgreSQL` with a socket or connection error             | Socket not running or wrong `DOCKER_HOST` | Step 1                           |
| Pull or image error                                                     | Image missing, and no network             | Step 2                           |
| `Failed to connect to user scope bus`                                   | No systemd user session                   | Ask the user to start the socket |

## Limits

- The port is fixed, so only one database run works per host at a time. A change
  to `tests/conftest.py` could let testcontainers choose a free port. That
  change is not part of this skill.
