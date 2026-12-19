# ADR-0069: Name the local development database

- **Status:** Accepted
- **Specs:** `docs/repository-setup.md`
- **Date:** 2026-12-19

## Context

The development launcher stores application tables in `postgres`, the default
administrative database. The connection URL does not identify it as a
Prozesswerk development installation.

## Decision

Create a database named `prozesswerk_dev` when the launcher creates a container.
Use it for all development connections. Leave existing containers unchanged.

## Consequences

The default administrative database stays separate from the application. Older
development containers need a reset to use the new name.

## History

- 2026-12-19: Accepted.
