# ADR-0133: Publish engine images to Docker Hub from CI

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-28

## Context

ADR-0120 builds the engine image from `deploy/Containerfile`, but only on a
developer's machine. A deployment that wants a tested image has to build it
itself. We want every push to `main` to produce an image that anyone can pull,
and no image from a commit that failed its tests. Pull requests need the same
checks, but must not reach the registry. Werkbank's CI uses the same split
(`../werkbank/.github/workflows`).

## Decision

Two workflows in `.github/workflows/` do this.

- `check.yml`, named "Check", runs on every push and every pull request, and by
  hand. A lint job runs `pre-commit` and checks story traceability. Three test
  jobs run the suite in parallel, and each writes its coverage data. A final job
  combines the data and requires 100 per cent coverage, as AGENTS.md requires.
  Skipping tests for some paths is not used, because the coverage gate needs the
  whole suite.
- `docker.yml`, named "Docker", starts when a "Check" run completes. It builds
  only if that run succeeded, the trigger was not a pull request, and the branch
  is `main`. It can also be started by hand, for a commit that passed "Check".
  It checks out `workflow_run.head_sha`, the commit that "Check" tested, not the
  tip of `main`. It then builds `deploy/Containerfile` with the repository root
  as context and pushes the result to `docker.io/madduck/prozesswerk`.

The trigger lists "Check" by name and by file path. When a pushed ref, such as
an old tag, holds an invalid `check.yml`, GitHub replaces the name with the
path, and a trigger that lists only the name does not fire.

Each image gets the tags `latest` and `sha-` followed by the first seven
characters of the commit. A run by hand sets `latest` only for `main`. The tags
will change later. The job logs in with the secrets `DOCKERHUB_USERNAME` and
`DOCKERHUB_TOKEN` in the `docker` environment, which the job names, and which
hold a Docker Hub access token with write scope. Unlike Werkbank, every action
here is pinned to a commit SHA.

## Consequences

Each push to `main` that passes its tests gives a pullable image, and a
deployment can pin the SHA. Pull requests run the checks but never reach the
registry, because the Docker workflow ignores them and they have no secrets. The
Docker Hub token lets the workflow overwrite any tag in the repository, so it
must be rotated if a workflow change leaks it. GitHub runs a `workflow_run`
workflow only from the default branch, so "Docker" takes effect after its file
merges to `main`. The test suite needs Docker on the runner, because it starts
PostgreSQL in a container, so a change to the test database setup must keep
working on GitHub-hosted runners. Release-only checks, such as
`check_stories.py --release`, do not run in CI.

## History

- 2026-12-28: Accepted.
- 2026-12-28: The tests moved into "Check", and "Docker" follows its result and
  builds the commit it tested.
- 2026-12-28: Publishing is limited to pushes to `main`. Checks run on every
  branch.
- 2026-12-28: The suite runs in parallel groups, and a final job enforces the
  coverage gate over all of them.
- 2026-12-28: Checks also run on pull requests. The tags are `latest` and
  `sha-`, as in Werkbank, and no longer include the branch name.
- 2026-12-28: The Docker job names the `docker` environment, which holds the
  secrets. Repository secrets alone are not visible to it.
- 2026-12-30: All workflows can be started by hand. The trigger also lists the
  path of `check.yml`, after "PyPI" did not start for `v0.2.0`.
