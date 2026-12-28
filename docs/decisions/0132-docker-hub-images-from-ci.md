# ADR-0132: Publish engine images to Docker Hub from CI

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-28

## Context

ADR-0120 builds the engine image from `deploy/Containerfile`, but only on a
developer's machine. A deployment that wants a tested image has to build it
itself. We want every push to produce an image that anyone can pull, and no
image from a commit that failed its tests.

## Decision

Two workflows in `.github/workflows/` do this.

- `check.yml`, named "Check", runs on every push. It runs `pre-commit` and the
  full test suite with 100 per cent coverage, as AGENTS.md requires.
- `docker.yml`, named "Docker", starts when a "Check" run completes. It builds
  only if that run succeeded and the push was to `main`. It checks out `workflow_run.head_sha`, the commit
  that "Check" tested, not the tip of the default branch. It then builds
  `deploy/Containerfile` with the repository root as context and pushes the
  result to `docker.io/madduck/prozesswerk`.

Each image gets the tags `main`, `sha-` and the first seven characters of the
commit, and `latest`. Pushes to other branches and git tags publish nothing. The job logs in with the repository secrets
`DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`, which hold a Docker Hub access token
with write scope. Every action is pinned to a commit SHA.

## Consequences

Each push that passes its tests gives a pullable image, and a deployment can pin
the SHA. The Docker Hub token lets the workflow overwrite any tag in the
repository, so it must be rotated if a workflow change leaks it. GitHub runs a
`workflow_run` workflow only from the default branch, so "Docker" takes effect
after its file merges to `main`. The test suite needs Docker on the runner,
because it starts PostgreSQL in a container, so a change to the test database
setup must keep working on GitHub-hosted runners. Release-only checks, such as
`check_stories.py --release`, do not run in CI.

## History

- 2026-12-28: Accepted.
- 2026-12-28: The test job runs before the image job, so a failing test blocks
  the image.
- 2026-12-28: The tests moved into "Check", and "Docker" follows its result and
  builds the commit it tested.
- 2026-12-28: Publishing is limited to pushes to `main`. Checks still run on
  every branch.
