# ADR-0119: Interfaces store opaque settings per person

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/user-stories.md`,
  `docs/threat-model.md`
- **Date:** 2026-12-25

## Context

An interface has settings that belong to a person, such as a theme or the
columns of a list. Browser storage does not follow the person to another
browser. A column or schema in the engine for each setting would tie every
interface change to an engine release.

## Decision

- `user_preferences` holds one JSON object per person and interface. The
  interface chooses its own name, such as `werkbank`.
- `GET /api/v1/auth/me/preferences/{client}` returns the object, or `{}`.
  `PATCH` merges top-level keys and returns the result. A null value removes its
  key. A replacing `PUT` would let two open tabs undo each other’s changes.
- Both routes act only on the caller’s own account. No route shows the settings
  to anyone else.
- The engine checks the format and the size, never the meaning. An object may
  have 16 KiB, and a person may have settings for 10 interfaces. Past either
  limit, the change returns 422 `preferences_limit`. Removing the last key of an
  object frees its place.
- The engine never uses these values for access or for the behaviour of a
  process. A value the engine needs becomes a column of its own, as the language
  did (ADR-0118).
- `PATCH` takes no `Idempotency-Key`, because repeating a change has the same
  effect. It records no system event. It needs `X-Prozesswerk-Request: 1`, and
  trusted origins may send it (ADR-0064).

## Consequences

An interface can add a setting without an engine change. It must check what it
reads, because an older or newer version of itself may have written the value.
Interfaces do not share settings. The interface name is a label, not a
permission: any client signed in as the person can read and change all of their
settings, so secrets do not belong there.

## History

- 2026-12-25: Accepted.
