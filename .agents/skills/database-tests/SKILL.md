---
name: database-tests
description:
  Run the prozesswerk test suite on a temporary PostgreSQL database that belongs
  to the current branch. The database is created, migrated and removed again.
  Use whenever you run pytest for tests that need a database, for the full suite
  before a commit, when a test fails with "Cannot start PostgreSQL", or when
  several branches test at the same time.
---

# Run database tests

`scripts/run_tests.py` does the whole run on the development server:

1. It creates the database `prozesswerk_test_BRANCH_HASH`.
2. It runs all migrations with `scripts.migrate`.
3. It runs pytest. The fixtures copy the migrated database for tests that
   commit, and add a blank one for the migration tests.
4. It drops these databases, also when a test fails.

It never touches the development data in `prozesswerk_dev`.

## Run the suite

From the root of the checkout or worktree that you are testing:

```sh
set -a; . ./env.example; set +a
uv run --locked python -m scripts.run_tests --cov-fail-under=100
```

Arguments go to pytest. For one file, add `--no-cov`, because the coverage floor
applies to the whole suite:

```sh
uv run --locked python -m scripts.run_tests tests/integration/test_pgqueuer.py --no-cov
```

Different branches can run at the same time. Two runs of one branch cannot.

Do not set `PROZESSWERK_TEST_DATABASE_URL` yourself, and never print or log it.
It holds the superuser password.

## If the server does not answer

The server is the development database in `deploy/compose.dev.yaml`. If you can
use the container engine, start it:

```sh
podman-compose -f deploy/compose.dev.yaml up -d
```

In a sandbox you most likely cannot. Do not start, stop or restart the container
engine or its service. Tell the user, run the tests that need no database
(`uv run pytest tests/unit tests/contract --no-cov`), and report the others as
not run.

## Failure reference

| Message                                      | Cause                                                     | Action                                                                                           |
| -------------------------------------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `… is not set. See env.example.`             | The settings are not loaded                               | Load `env.example` as above                                                                      |
| `Another test run is using the database …`   | A run of this branch is active                            | Wait for it. PostgreSQL frees the name when that run ends or dies                                |
| `The tests need one password for all four …` | The server uses other passwords than `env.example`        | Ask the user                                                                                     |
| `connection refused`, `server closed the …`  | The server is not running                                 | See above                                                                                        |
| `password authentication failed`             | The data volume was made with other passwords             | Tell the user. Only `down -v` and a new start change them, and that deletes the development data |
| `role "migrator" does not exist`             | The data volume is older than the roles                   | As above                                                                                         |
| `Cannot start PostgreSQL`                    | pytest was started directly and found no container engine | Use `scripts.run_tests`                                                                          |

## Without the development server

If `PROZESSWERK_TEST_DATABASE_URL` is not set, `uv run pytest` starts its own
PostgreSQL container. CI does that. See
[repository setup](../../../docs/repository-setup.md#run-the-tests-in-a-container).
