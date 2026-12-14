# ADR-0016: CEL for conditions, expressions and quorum

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Conditions and quorum rules must be deterministic and free of side effects, so arbitrary Python is out. Decision tables were considered as a non-engineer-readable alternative.

## Decision

Sequence flow conditions, derived values and quorum expressions use Common Expression Language. Named helpers (`one`, `majority`, `all`, `count`, `percent`) are declared in the evaluation environment. CEL is the only expression language in the engine. DMN was considered and rejected: it would add a second expression language and a second place where rules live.

## Consequences

Helper names must not clash with CEL list macros; confirmed during implementation. Reviewers read CEL expressions in the designer (ADR-0033). If that proves too hard for non-engineers, revisit with a new ADR.

## History

- 2026-12-13: Accepted.
- 2026-12-13: Rejected DMN as a second expression language. CEL retained.
