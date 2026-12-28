# ADR-0132: Publish engine images to Docker Hub from CI

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-28

## Context

ADR-0120 builds the engine image from `deploy/Containerfile`, but only on a
developer's machine. A deployment that wants a tested image has to build it
itself. We want every push to produce an image that anyone can pull.

## Decision

`.github/workflows/docker.yml` builds `deploy/Containerfile` with the repository
root as context on every push, and pushes the result to
`docker.io/madduck/prozesswerk`. It tags each image with the branch name, the
commit SHA and, on the default branch, `latest`. A pushed git tag gives its own
tag. The job logs in with the repository secrets `DOCKERHUB_USERNAME` and
`DOCKERHUB_TOKEN`, which hold a Docker Hub access token with write scope. Pull
requests do not build, because forks do not receive the secrets. Every action
is pinned to a commit SHA.

## Consequences

Each push gives a pullable image, and a deployment can pin a SHA. The Docker Hub
token lets the workflow overwrite any tag in the repository, so it must be
rotated if a workflow change leaks it. The job builds the image but runs no
tests, so a broken image is published if it still builds. Tests remain the
developer's job until a later decision adds them to CI.

## History

- 2026-12-28: Accepted.
