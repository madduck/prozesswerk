# ADR-0117: Shared schemas live outside the API package

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`
- **Date:** 2026-12-25

## Context

The processes and notifications layers return response models from
`prozesswerk.api.schemas`. Importing that module first runs the `api` package,
which imports the routes, which import the processes layer back. A fresh import
of a processes module therefore fails with a circular import error, and the
tests only avoid it by import order.

## Decision

- The request and response models live in `prozesswerk/schemas.py`.
- `prozesswerk.api.schemas` no longer exists. Routes, the CLI and the lower
  layers import `prozesswerk.schemas`. There is no compatibility re-export.
- The rule that the models are shared by routes and the CLI does not change.

## Consequences

The processes and notifications layers no longer depend on the API package, and
each of them imports on its own. Every importer changes in one commit, so an old
import path fails at once instead of lingering.

## History

- 2026-12-25: Accepted.
