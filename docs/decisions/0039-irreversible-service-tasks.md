# ADR-0039: Irreversible service tasks

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

A service task may have effects that cannot be repeated, such as charging a card or sending a notice. Reverting past such a task would repeat the effect.

## Decision

A service task may declare `pw:reversible="false"`. The default is `true`. A revert that would pass an irreversible service task is refused, for everyone, including the starter. The refusal names the task.

## Consequences

Designers decide which tasks are irreversible, and the engine enforces it. Correcting an effect that has already happened is handled outside the engine.

## History

- 2026-12-13: Accepted. Attribute spelled `pw:reversible`.
