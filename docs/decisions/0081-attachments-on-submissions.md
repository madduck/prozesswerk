# ADR-0081: Attachments on task submissions

- **Status:** Proposed
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`,
  `docs/operations.md`, `docs/threat-model.md`
- **Date:** 2026-12-20

## Context

A step sometimes needs a file from its actor, such as a signed scan or a
spreadsheet. Two actors may each submit a file, and a later step needs both
without access to the bucket or to their other work (ADR-0066).

Forms are JSON Schema, and a JSON value cannot carry file bytes. Submission data
is stored as JSON and as `DataRecord`s. Nothing in the engine stores or serves
uploaded files. The bundle upload (ADR-0048) is not an attachment.

The notes already hold a deferred proposal for private object storage
(`docs/notes-to-future-self.md`, "File deliverables"). This ADR answers its open
questions as recommendations. None of them is decided until the owner accepts
this ADR.

## Decision

Proposed. The engine stores references to files, never the files. An operator
provides the storage. The engine depends on a storage interface, not on a
vendor. The first adapter is S3-compatible.

**Storage.** Each upload is an opaque object ID in a private bucket, and the
engine records the object version. Operators who do not provide storage cannot
enable attachment fields. Their deployments reject them at deploy, so no
half-working attachment reaches a run.

**Upload.** The client uploads straight to storage with a short-lived signed PUT
URL. The engine signs the URL for one object ID, one size bound and one media
type, and records a pending upload row. The client never supplies a storage URL.
At submission, the engine reads the object metadata from storage. It checks the
size, the SHA-256 digest recorded by the client, the media type and the scan
status before it accepts the submission. A direct upload therefore skips the
engine’s byte checks only until submission, and submission is where they are
enforced.

**Binding.** A pending upload belongs to one user, one assignment and one field.
A submission may reference only uploads bound to its own assignment and field.
The submission stores the immutable object version, size, media type and digest
with the protected submission (ADR-0066).

**Retrieval.** The same field grants as text apply (ADR-0066): the actor while
the step waits, and the starter or a named participant after completion. The
engine checks the grant on each request, then issues a signed GET URL with a
time limit of five minutes. This matches the accepted staleness bound for access
tokens (`docs/auth.md`). A revoked grant therefore stops new downloads at once,
and an issued URL stops working within five minutes. Replays use references,
never bytes or URLs.

**Abandoned uploads.** A pending upload that has no submission after 24 hours is
deleted from storage and from the database by a cleanup job. The job writes no
event, because no run state changes. It logs only counts, never filenames.

**Scanning.** A scan is required before a submission is accepted. Without a
configured scanner, attachment fields are refused at deploy. If the scanner is
down, or a scan has not finished, the submission is refused with a problem type
and the upload stays pending. Failure is closed.

**Limits.** Limits are engine configuration (`AttachmentConfig`), following the
pattern of `BundleConfig` (ADR-0048). Proposed defaults: 25 MiB per file, 100
MiB per submission, and a media type allow-list in config. A definition may
narrow the allow-list but not widen it. All values are proposals until the first
deployment.

**Filenames and URLs.** Filenames, storage keys and signed URLs stay out of
events, logs and error bodies. The filename is stored with the protected
submission and shown only to readers with the grant.

## Consequences

Operators must run object storage with versioning, a scanner and a backup plan
before they can use attachments. That is a real cost, and it is why the feature
is off by default.

The engine stays out of the byte path. Its checks happen at submission, so a
client that uploads a large file and then fails to submit leaves only a pending
row to clean up.

Five minutes of access after revocation is a window, not an immediate stop. A
stricter requirement would need a download gateway that checks each request. We
do not choose that now because it puts the bytes through the engine.

Retention and erasure of files follow the deferred data erasure decision
(`docs/notes-to-future-self.md`). Attachments are in its scope, so no file is
kept past its submission’s erasure.

Restoring a database without its objects, or the reverse, leaves submissions
pointing at missing or stale objects. Restore must check each referenced object
version and digest. A submission whose object is missing is marked, and nobody
can download it. This is an open item, see below.

## Open decisions for the owner

These are policy choices. Each needs a decision before this ADR is accepted.

1. **Scanner.** Is a scanner required for every deployment, or only for those
   that enable attachments? The recommendation above is attachments only.
2. **Window after revocation.** Accept the five-minute window, or require a
   gateway? The recommendation is the window.
3. **Limits.** Confirm or change the proposed defaults, and whether the
   allow-list ships empty or with a default set.
4. **Abandoned uploads.** Confirm 24 hours.
5. **Backup consistency.** What does “consistent” mean for a restored
   submission: restore from the same point in time for both stores, or verify
   each reference and mark the broken ones? The recommendation is verify and
   mark, because object versioning across the two stores cannot be guaranteed by
   the engine alone.
6. **Erasure.** Confirm that files fall under the deferred erasure decision.

## Alternatives considered

- **Bytes through the engine.** Simpler for clients and checks every byte, but
  it makes the API process hold large bodies and makes it own storage. Rejected.
- **Storage URLs supplied by the client.** Rejected. The engine would trust a
  caller-chosen location (threat model, ADR-0066).
- **Fail open when scanning is down.** Rejected. A file that could not be
  scanned is treated as unsafe.

## History

- 2026-12-20: Proposed. Draft for review. The open decisions are not accepted.
