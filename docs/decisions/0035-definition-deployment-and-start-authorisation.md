# ADR-0035: Definition deployment and start authorisation

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Deploying a definition changes what the engine will do for everyone, so it is an elevated privilege. Once a definition exists, the people who may start it are a property of the process, not of the engine.

## Decision

Deploying a definition requires membership of the `Designers` group. Deployment is separate from administration. Each definition declares its start rule: which callers may start it, as a group, a named person, or any authenticated user. The engine checks the rule when a start is requested, and refuses callers who do not match it.

## Consequences

Starting a process needs no deployment privilege, so designers and starters can be different people. Changing who may start a process means deploying a new version, which is recorded.

## History

- 2026-12-13: Accepted.
- 2026-12-13: Deployment group confirmed as `Designers`.
