# ADR-0084: Group deletion and definition downloads

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/user-stories.md`, `docs/data-model.md`,
  `docs/auth.md`
- **Date:** 2026-12-21

## Context

Administrators need to remove groups they no longer use, and to read the BPMN
and bundle of a deployed definition. Neither was possible through the API. Users
cannot be hard-deleted: events, tasks and sessions refer to them.

## Decision

- `DELETE /api/v1/groups/{group}` deletes a group and every membership in it,
  from local and provider sources. It is refused with 409 for `Administrators`
  (`group_protected`) and for a group that a deployed definition names
  (`group_in_use`). Definitions are immutable, so their references must stay
  valid. The event `GroupDeleted` is recorded (migration 0022). The application
  role gains `DELETE` on `group`.
- Removing a person from the engine stays deactivation (ADR-0077). A deleted
  user would break the history of every run they touched.
- `GET /api/v1/definitions/{id}/xml` returns the deployed `process.bpmn` as
  `application/xml` with `X-Content-Type-Options: nosniff`.
- `GET /api/v1/definitions/{id}/bundle` returns the stored files as a ZIP.
- Both download routes are for designers and administrators (ADR-0035). The list
  and summary stay open to every authenticated user, as before.

A bundle is a ZIP because a definition is a folder: `process.bpmn`, a
`templates/` folder of plain-text email wording (ADR-0048), and an `assets/`
folder of binary files. The engine stores each file separately. The ZIP is the
form that deploys in one request.

## Consequences

Deleting a group is permanent, and the audit event records only its id. A
provider sync that later sees the group name ignores it, as it does for unknown
groups (ADR-0003), so a deleted group does not come back by itself.

The download routes have no CLI command yet, and the CLI coverage test lists
them as exemptions. A CLI command is a small follow-up.

## History

- 2026-12-29: Every signed-in user reads the XML (ADR-0137). The bundle stays
  with editors.
- 2026-12-24: Designers may download too. The modeler needs the BPMN of the
  version it edits.
- 2026-12-21: Uploads may also be a plain `process.bpmn` (ADR-0088). The ZIP
  stays the stored and downloaded form.
- 2026-12-21: Accepted.
