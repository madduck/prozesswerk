# ADR-0035: Definition deployment and start authorisation

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Deploying a definition changes what the engine will do for everyone, so it is an
elevated privilege. Once a definition exists, the people who may start it are a
property of the process, not of the engine.

## Decision

Deploying a definition requires an active account in the `Designers` or
`Administrators` group. The same people may read the files of any version
(ADR-0084). Each definition declares its start rule: which callers may start it,
as a group, a named person, or any authenticated user. The engine checks the
rule when a start is requested, and refuses callers who do not match it.

## Consequences

Administrators could already add themselves to `Designers`, so letting them
deploy grants no new power in practice. A designer needs no administrator
rights.

Starting a process needs no deployment privilege, so designers and starters can
be different people. Changing who may start a process means deploying a new
version, which is recorded.

## History

- 2026-12-24: Administrators may deploy too, so that designers and
  administrators can edit definitions in the modeler (ADR-0033). Deactivated
  accounts are refused at once, not when their access token expires.
- 2026-12-13: Accepted.
- 2026-12-13: Deployment group confirmed as `Designers`.
