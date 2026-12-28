# ADR-0135: Take the version from git tags with hatch-vcs

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-28

## Context

`pyproject.toml` held the version by hand, so it could drift from the release
tag. The publish workflow (ADR-0134) only caught that by refusing a mismatch.
The build backend, `uv_build`, cannot derive a version from git.

## Decision

The version comes from git tags. `pyproject.toml` declares `version` as dynamic,
and the build uses `hatchling` with `hatch-vcs`. A tag such as `v0.1.0` gives
version `0.1.0`. Commits after a tag give a development version. The
`pwk --version` flag prints the version in the package metadata.

Images are built from a context without `.git`. The caller passes the version in
`SETUPTOOLS_SCM_PRETEND_VERSION`, which `hatch-vcs` honours. The Docker workflow
and local builds take it from `uvx --with hatch-vcs --from hatch hatch version`,
which runs in the checkout.

## Consequences

The version lives in one place: the git tag. An installed package reports the
version of the commit it was built from, but not whether that checkout was
dirty. An editable install keeps the version it had at install time, so after
new commits run `uv sync` again. A local image build needs the variable
exported, or it fails with the `hatch-vcs` message.

The publish check reads the wheel name instead of `uv version`, which refuses
dynamic versions. The PyPI checkout fetches tags and full history, so
`hatch-vcs` can see them.

## History

- 2026-12-28: Accepted.
