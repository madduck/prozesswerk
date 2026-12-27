# ADR-0014: Immutable, versioned definitions

- **Status:** Accepted
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

Changing a process while runs run can change their meaning, which breaks audit
and replay.

## Decision

Definitions are stored with a content hash and a version. A run pins its
definition for life. For now, a running run is never moved to another version.
Migration is not supported, and no migration command exists.

Deploying makes the content the latest version of its process. Compare the hash
with the latest version only. If they match, return that version. Otherwise,
create a new version, even if an older version has the same content. Restoring
version 1 when version 3 is the latest therefore creates version 4. Several
versions of a process may share a hash, so the hash is not unique.

A restored version is a normal deployment. It resolves its participants again,
records who deployed it and when, and emits `DefinitionDeployed`. A retry with a
live idempotency key still returns the version it first produced.

Hash logical file contents with SHA-256, not the ZIP representation. Sort by
relative path in Unicode code point order. For each file, hash the UTF-8 path
then the file bytes. Prefix each of these two byte sequences with its length as
an unsigned eight-byte big-endian integer. Store the lowercase hexadecimal
digest. Repacking identical files must not create another version.

## Consequences

Deploying a changed definition never affects runs already in progress.

The latest version is always the highest number, so no separate pointer to a
current version is needed. Older content can be restored from the CLI and from
the modeler (ADR-0033) by deploying it again.

Deploying an old file by mistake now makes it the latest version. Before, the
engine returned the old version, which could not start runs.

Migration `0034` removes the unique constraint on `bundle_hash`. Its downgrade
refuses while two versions share a hash (ADR-0099).

## History

- 2026-12-27: Deploying an archived process also restores it (ADR-0128).
- 2026-12-24: Compare content with the latest version only, so that older
  content can be restored as a new version. Before, identical content returned
  any existing version, and a superseded version cannot start runs.

- 2026-12-16: Migration `0012` stores immutable versions, files, actor bindings
  and start rules. A UUID identifies each start rule because its reference can
  be null. Enforce uniqueness including null references.

- 2026-12-15: Define the bundle digest independently of archive metadata.

- 2026-12-13: Accepted.
- 2026-12-13: Migration removed from scope. Runs already in progress stay on
  their pinned version. Revisit in the notes file.
- 2026-12-13: A definition is a bundle, not only its XML (ADR-0048).
