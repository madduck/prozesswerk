# ADR-0108: Editing from a base version

- **Status:** Accepted
- **Specs:** `docs/api.md`
- **Date:** 2026-12-24

## Context

The modeler (ADR-0033) edits the BPMN of a deployed version and deploys the
result. Three things can go wrong without an error:

- A plain BPMN upload has no templates or assets (ADR-0088), so an edit would
  drop them.
- Two people can edit the same version. The second deployment would hide the
  changes of the first.
- Versions belong to a process by its name. A changed name would start a
  separate process, and a new process with a taken name would become a version
  of the old one.

## Decision

Deploy and validate accept an optional `base` query parameter.

- A definition ID names the version that was edited. The upload must be plain
  BPMN. The engine adds the other files of that version. It refuses the upload
  with 409 `base_superseded` if that version is not the latest, and with 422
  `process_renamed` if the process name differs.
- `none` asks for a new process. The engine refuses it with 409 `process_exists`
  if a version with that name exists.
- Without `base`, deployment works as before.

Deployment compares the base under the lock that assigns version numbers. A
retry with a live idempotency key returns its first result before this check,
because the retried deployment has itself replaced the base.

## Consequences

The browser needs no ZIP library. The modeler cannot change templates or assets;
that still takes a ZIP. It cannot rename a process either.

The CLI does not offer `base`, so a CLI deployment can still replace a version
that its author has not seen.

## History

- 2026-12-24: Accepted.
