# ADR-0012: CLI and API stay in sync

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

A CLI and an API that evolve separately drift apart, and operators then lose trust in both.

## Decision

Routes and CLI commands share schemas from `prozesswerk.schemas` (ADR-0117). The CLI calls the API over HTTP. Every route must map to a CLI command or to a recorded exemption. A test enforces this. CLI tests run against the real application through the API test transport. The only exception is `admin bootstrap`.

## Consequences

Adding a route requires a CLI command or an exemption in the same change.

## History

- 2026-12-13: Accepted.
- 2026-12-25: The shared schemas moved to `prozesswerk.schemas` (ADR-0117).
