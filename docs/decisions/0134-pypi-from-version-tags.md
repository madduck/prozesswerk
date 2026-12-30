# ADR-0134: Publish the package to PyPI from version tags

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-28

## Context

ADR-0133 publishes container images from pushes to `main`. The Python package
has no release path yet. A release should be a deliberate act, and it should
ship only code that passed "Check". Publishing on every push to `main` would
upload a new version whenever the version has not changed, and PyPI rejects such
uploads.

## Decision

`.github/workflows/pypi.yml`, named "PyPI", starts when a "Check" run completes.
It publishes only if that run succeeded, the trigger was not a pull request, and
the name of the ref starts with `v`. It can also be started by hand for a tag
whose commit passed "Check". It checks out `workflow_run.head_sha`, the commit
that "Check" tested, with its tags. It stops unless the ref is a version tag on
that commit. It builds the distributions with `uv build`, then refuses to
continue unless the wheel carries the version that the tag names (`v` followed
by the version). It then uploads them with `uv publish`.

The job uses PyPI trusted publishing through the `pypi` environment, so the
repository stores no PyPI token. The job needs `id-token: write` and nothing
more. The workflow runs beside "Docker" and neither waits for the other.
"Docker" is unchanged and still publishes only from `main`.

## Consequences

A tag gives a package on PyPI only if its tests passed on that commit. A tag
that does not match the version git derived fails before upload. A branch whose
name starts with `v` passes the filter, but the tag check stops it unless a tag
with the same name is on the same commit. PyPI never accepts the same version
twice, so a failed upload needs a new version. Trusted publishing must be
configured on PyPI before the first tag, and the `pypi` environment should allow
only `main`, which is the ref of a `workflow_run` job, and `v*` tags. Like
"Docker", this workflow takes effect only after its file merges to `main`,
because `workflow_run` runs from the default branch.

## History

- 2026-12-28: Accepted.
- 2026-12-28: The version comes from git tags, not `pyproject.toml` (ADR-0135).
  The check reads the wheel name.
- 2026-12-30: The workflow can be started by hand, and checks that the ref is a
  tag on the tested commit. The `pypi` environment must also allow `main`.
