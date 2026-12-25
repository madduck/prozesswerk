# ADR-0121: Process icons as opaque names

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

The interface shows each process with an icon. The icon is a presentation
choice, and the engine knows no UI (ADR-0047). A process needs a way to name its
icon, and the interface needs to find that name in the definition.

## Decision

- A process declares its icon with `<pw:icon name="…"/>` in its extension
  elements. It declares at most one. Without it, the process has no icon.
- `name` is a Lucide icon name in kebab-case. It matches the pattern
  `[a-z][a-z0-9-]{0,62}`, the same shape as webhook names (ADR-0093). The engine
  does not check that the name exists in Lucide.
- Deployment refuses a malformed name with `invalid_icon`.
- The definition view returns `icon`, the name or null. The engine reads it from
  the pinned `process.bpmn`, as it reads the start form. No column is added.
- The interface maps names to Lucide glyphs and shows a default icon for a name
  it does not know.

## Consequences

- No migration and no new route. The icon is part of the BPMN, so it is part of
  the bundle hash. Changing it creates a new version (ADR-0014).
- The engine cannot reject a misspelt name that is well formed. Such a process
  shows the default icon until its designer deploys a corrected version.
- Processes cannot bring their own artwork. Uploaded icon files would need an
  asset route and a file-type policy. That is a separate decision.

## History

- 2026-12-25: Accepted.
