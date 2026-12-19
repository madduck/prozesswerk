# ADR-0070: Name the CLI command `pwk`

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/operations.md`
- **Date:** 2026-12-19

## Context

People type the CLI command often. `prozesswerk` is long to type.

## Decision

The installed command is `pwk`. The package, the configuration and state
directories, and the token audience keep the name `prozesswerk`.

## Consequences

Commands are shorter to type. Scripts that call `prozesswerk` must change to
`pwk`. There is no `prozesswerk` alias.

## History

- 2026-12-19: Accepted.
