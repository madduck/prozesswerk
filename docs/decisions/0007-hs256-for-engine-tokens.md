# ADR-0007: HS256 for engine tokens

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

Engine tokens need a signing scheme. Asymmetric signing is only needed when another service must verify them.

## Decision

Engine tokens are signed with HS256 using a secret from settings. Verification pins HS256 and rejects every other algorithm, including `none`.

## Consequences

Only the engine verifies these tokens. If another service must verify them, this ADR is superseded by an asymmetric one.

## History

- 2026-12-13: Accepted.
