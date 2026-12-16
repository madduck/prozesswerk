# ADR-0014: Immutable, versioned definitions

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Changing a process while runs run can change their meaning, which breaks audit
and replay.

## Decision

Definitions are stored with a content hash and a version. Identical content
returns the existing version. A run pins its definition for life. For now, a
running run is never moved to another version. Migration is not supported, and
no migration command exists.

Hash logical file contents with SHA-256, not the ZIP representation. Sort by
relative path in Unicode code point order. For each file, hash the UTF-8 path
then the file bytes. Prefix each of these two byte sequences with its length as
an unsigned eight-byte big-endian integer. Store the lowercase hexadecimal
digest. Repacking identical files must not create another version.

## Consequences

Deploying a changed definition never affects runs already in progress.

## History

- 2026-12-16: Migration `0012` stores immutable versions, files, actor bindings
  and start rules. A UUID identifies each start rule because its reference can
  be null. Enforce uniqueness including null references.

- 2026-12-15: Define the bundle digest independently of archive metadata.

- 2026-12-13: Accepted.
- 2026-12-13: Migration removed from scope. Runs already in progress stay on
  their pinned version. Revisit in the notes file.
- 2026-12-13: A definition is a bundle, not only its XML (ADR-0048).
