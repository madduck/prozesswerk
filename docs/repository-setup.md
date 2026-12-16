# Repository setup

## Working with an existing checkout

From the repository root, run `uv sync --locked`. Tests need a Docker-compatible
API and a free port at `127.0.0.1:15432`. For rootless Podman, see the
[container instructions](#6-database-and-test-harness) below. Run one database
test suite at a time.

```sh
uv run pre-commit run --all-files
uv run pytest --cov-fail-under=100
```

The team sign-off test now runs against PostgreSQL. Before committing, follow
[the README review](testing.md#readme-review) and
[the contributor instructions](../AGENTS.md).

## Original repository setup (historical)

The sections below record the initial bootstrap plan. Do not repeat the setup or
apply its temporary test skips to an existing checkout.

For an agent setting up the repository for the first time. Follow the steps in
order. Stop and ask the human where a step says "ask". Do not guess at
approvals.

The zip you have been given contains `AGENTS.md`, `docs/` and `examples/`.
Unpack it at the root of the repository, so that `AGENTS.md` sits beside `docs/`
and `examples/`.

## 0. Read first

1. Read `AGENTS.md` in full. Its rules apply to everything below.
2. Read `docs/repository-setup.md` (this file) to the end before running
   anything.
3. Check the working tree and the current branch. Do not overwrite existing
   files (`AGENTS.md` section: Git and files).

## 1. Branch

Create `feature/bootstrap` from `main`. Do not commit to `main`.

## 2. Tooling and dependencies

Python 3.11 or later is required, by httpx2 and PgQueuer. Use `uv`.

Create `pyproject.toml` with `uv init --package prozesswerk` if none exists,
then set `requires-python = ">=3.11"`.

Runtime dependencies, each approved in the specs:

| Package                     | Why                                | Source                 |
| --------------------------- | ---------------------------------- | ---------------------- |
| fastapi                     | API                                | ADR-0045               |
| uvicorn[standard]           | ASGI server                        | ADR-0061               |
| sqlmodel, sqlalchemy        | Persistence                        | ADR-0053               |
| alembic                     | Migrations                         | operations.md          |
| psycopg[binary]             | PostgreSQL driver                  | ADR-0053               |
| authlib                     | OIDC browser flow                  | ADR-0001               |
| cryptography                | Provider credential encryption     | ADR-0058               |
| pyjwt                       | Token validation and engine tokens | ADR-0007               |
| argon2-cffi                 | Password hashing                   | ADR-0004               |
| typer                       | CLI                                | ADR-0010               |
| pydantic-settings           | Configuration                      | ADR-0010               |
| httpx2                      | CLI HTTP client                    | ADR-0010               |
| platformdirs                | CLI paths                          | ADR-0010               |
| pgqueuer                    | Background jobs                    | ADR-0020               |
| spiffworkflow               | BPMN execution                     | ADR-0015 (spike first) |
| inline-snapshot (dev group) | Golden-run expected values         | ADR-0057               |

**CEL library.** `cel-expr-python` is approved as a runtime dependency. ADR-0056
lists the remaining checks before the engine accepts uploaded expressions.

**inline-snapshot.** Approved (ADR-0057). It manages the expected traces in
golden runs, so it goes in the `dev` group.

Development dependencies, in the `dev` group: pytest, pytest-cov,
testcontainers, ruff, mypy, pre-commit. These are tooling, not runtime, and need
no approval beyond this list.

Commands: `uv add <package>`, `uv add --group dev <package>`,
`uv sync --locked`.

## 3. Layout

```
src/prozesswerk/
  api/          FastAPI routes and request/response schemas (shared with the CLI)
  auth/         OIDC, sessions, local accounts, group sync
  cli/          Typer application
  config/       Settings groups: Auth, OIDC, Session, Bundle, Cleanup
  db/           SQLModel models, engine and session setup
  processes/    Bundle loading, BPMN subset validation, actor resolution, completion rules, routing
  queue/        PgQueuer wiring and job definitions
  notifications/ Email and webhook delivery, bindings
  testing/      Golden-run harness (used by tests/golden)
migrations/     Alembic
tests/
  unit/
  integration/
  golden/       Golden-run tests, already present in the zip
  contract/     API and CLI contract tests
  security/     One file per threat group
examples/       Process bundles for golden runs, already present in the zip
```

Create the packages with empty `__init__.py` files. Do not create modules the
specs do not name yet.

## 4. Lint, types and tests

`pyproject.toml` must include:

- Ruff for linting and formatting.
- Mypy in strict mode for `src/`.
- Pytest with a `story` marker registered, so `@pytest.mark.story("US-...")` is
  valid.
- Coverage: `branch = true`, `fail_under = 100`, source `src/prozesswerk`.
- Pytest collects from `tests/` and does not collect `examples/`.

Coverage exclusions are allowed only with a comment giving the reason, one per
line (`AGENTS.md`, Testing).

## 5. Pre-commit

Create `.pre-commit-config.yaml` with local hooks that run the same tools as the
commands below, using the project's `uv` environment:

- ruff check and ruff format
- mypy
- a story-traceability check (see step 7)

`AGENTS.md` names this file as authoritative with `pyproject.toml`. Keep the two
consistent.

## 6. Database and test harness

- Tests run against PostgreSQL in a container, through testcontainers
  (`docs/testing.md`, Principles). No SQLite.
- Add a `tests/conftest.py` that starts one PostgreSQL container per test
  session, and gives each test its own database or a rolled-back transaction.
- Testcontainers needs a Docker-compatible API. If it cannot start PostgreSQL,
  fail with a clear message. Do not skip the tests.
- To use rootless Podman on Linux with a systemd user session, run these
  commands in the worktree. The first command starts the socket for this
  session. The other settings apply only to the test command.

  ```sh
  systemctl --user start podman.socket
  DOCKER_HOST="unix://${XDG_RUNTIME_DIR}/podman/podman.sock" \
    TESTCONTAINERS_RYUK_DISABLED=true \
    uv run pytest tests/integration --no-cov
  ```

  Use the local image `docker.io/library/postgres:17`. The fixture publishes
  PostgreSQL only on `127.0.0.1:15432`. Allow TCP connections to that address
  from the test session. Leave the port free and run one database suite at a
  time per host. The fixture removes the container on normal exit. With the Ryuk
  cleanup service disabled, an interrupted test can leave a container behind.
  Keep the socket private to your user.

- Initialise Alembic under `migrations/`, pointing at the SQLModel metadata.
  Create the baseline revision empty. The first real migration comes with the
  data model's first area, not now.
- Implement the golden harness with the engine. Until then, keep the existing
  team sign-off snapshot and the explicit skip (ADR-0059).

## 7. Story traceability check

Add a small script, `scripts/check_stories.py`, that:

1. Reads story IDs from `docs/user-stories.md`, ignoring those marked withdrawn.
2. Collects `story` markers from `tests/`.
3. Rejects new gaps and unknown markers. Follow `docs/testing.md` for the
   temporary baseline and release check.

Run it from pre-commit and from the test command.

## 8. Verify

Run, in this order:

```sh
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run python scripts/check_stories.py
uv run pytest --cov-fail-under=100
```

Expected at this point:

- Ruff, mypy and the development story check pass.
- Pytest reports the pending stories and the team sign-off skip. Keep 100%
  statement and branch coverage for implemented code.

Report each command's result to the human as it is. Do not claim the suite
passes.

## 9. Commit

One commit, scope-prefixed:
`repo: bootstrap project layout, tooling and golden example`. It contains the
layout, configuration, the golden example and its test, and the traceability
script. It does not contain secrets, `.env` files, or generated caches.

Push nothing. Merging is the human's decision.

## 10. Then stop

Do not start the SpiffWorkflow spike or the PgQueuer check. They are next steps,
recorded in the notes file, and the human will start them.
