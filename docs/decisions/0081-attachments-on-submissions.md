# ADR-0081: Attachments on task submissions

- **Status:** Superseded by ADR-0082. The code from `9416357` on branch
  `docs/attachments-adr` is kept only in history.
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
questions. It is not accepted until the owner accepts it.

Deployment assumption: one API process. Scaling out is not planned. If that
changes, revisit the local backend and the cleanup job (see Consequences).

## Decision

Proposed. The engine stores references to files, never the files in a submission
row. Storage is one of two backends behind one interface:

- **Object storage** (S3-compatible), provided by the operator.
- **Local filesystem**, the fallback when no object storage is configured.

**Identity.** Each stored file is named by its SHA-256 digest. The engine
computes the digest itself while it reads the bytes. It never trusts a digest
supplied by a client. The file’s digest, size and media type are recorded with
the protected submission (ADR-0066). Two identical uploads share one stored
file. A row per upload still records who uploaded it and where it was bound.

**Deleting.** A stored file is removed only when no upload row refers to its
digest. Erasure removes the rows of one upload, then deletes the file if nothing
else refers to it.

**Upload, object storage.** The client uploads straight to storage with a
short-lived signed PUT URL. The engine signs it for one pending upload, one size
bound and one media type. The client never supplies a storage URL. At
submission, the engine reads the object, recomputes its digest, and checks the
size, media type and scan result before it accepts the submission.

**Upload, local filesystem.** The client uploads to the engine. The engine
streams the body to a temporary file in the store directory, counting bytes and
hashing as it goes. It refuses the upload as soon as a limit is exceeded. It
then moves the file to its digest name. A failed or aborted upload leaves no
file under a digest name.

**Binding.** A pending upload belongs to one user, one assignment and one field.
A submission may reference only uploads bound to its own assignment and field.

**Retrieval.** The same field grants as text apply (ADR-0066): the actor while
the step waits, and the starter or a named participant after completion. The
engine checks the grant on every request.

- Object storage: the engine issues a signed GET URL with a five-minute limit. A
  revoked grant stops new downloads at once, and an issued URL stops working
  within five minutes. This window is accepted.
- Local filesystem: the engine streams the bytes itself after the grant check.
  Revocation takes effect on the next request.

Downloads are sent as attachments (`Content-Disposition: attachment`) with
`X-Content-Type-Options: nosniff`, so a browser does not render an uploaded file
inline. Replays use references, never bytes or URLs.

**Abandoned uploads.** A pending upload that has no submission after 24 hours is
deleted by a cleanup job, together with its file if no other row refers to it.
The job writes no event, because no run state changes. It logs counts only,
never filenames.

**Scanning.** The scanner is ClamAV’s `clamd` daemon, run by the operator on a
private address or socket. The engine streams each file to it with the `clamd`
INSTREAM command and reads back clean or infected. The engine ships no scanner,
and it adds no HTTP layer in front of `clamd`.

- Scanner configured (`scanner = { clamd = "…" }`): a submission is accepted
  only after a clean verdict. If `clamd` errors, times out or is unreachable,
  the submission is refused and the upload stays pending. Failure is closed.
- Scanner set to `none` (`scanner = "none"`): attachments are accepted
  unscanned. The deployment must say so in config. Without either setting, the
  engine refuses to enable attachment fields at startup. The deployment then
  accepts that a malicious file can reach another person’s download. The
  download headers above reduce, but do not remove, that risk.
- `clamd` has no authentication. Its address must stay on a private network or a
  local socket. Its file size limit must be at least the per-file limit in
  `AttachmentConfig`, or large files fail to scan.

**Limits.** Limits are engine configuration (`AttachmentConfig`), following the
pattern of `BundleConfig` (ADR-0048). Proposed defaults: 25 MiB per file, 100
MiB per submission, and a media type allow-list in config. A definition may
narrow the allow-list but not widen it. All values are proposals until the first
deployment.

**Filenames and URLs.** Filenames, storage keys, digests paired with names, and
signed URLs stay out of events, logs and error bodies. The filename is stored
with the protected submission and shown only to readers with the grant.

## Consequences

The local backend needs no extra service. Its files live on the one node that
runs the API, and there is no failover for them. The directory must be backed up
together with the database (see below). It must not be served as static files.

The cleanup job and the local store assume a single API process. Two processes
would race on the same temporary files and digest names. A move to several
processes needs this ADR revisited.

Object storage needs operator effort: versioning and a backup plan. Running
attachments without `clamd` is possible, but only with `scanner = "none"`, and
then there is no malware check.

Identity by digest makes identical uploads share storage and makes the digest a
built-in integrity check on each read. It also means that anyone who holds the
exact file can confirm that it is stored, so the digest must never be a
credential. Access always goes through the grant check.

Object storage keeps the five-minute window after revocation. The local backend
does not have it, because the engine streams the bytes there.

Retention and erasure follow the deferred data erasure decision
(`docs/notes-to-future-self.md`). Attachments are in its scope, so no file is
kept past its last referring row.

Restoring the database without its files, or the reverse, leaves rows pointing
at missing files. Restore must check each referenced digest. A submission whose
file is missing is marked, and nobody can download it.

## Open decisions for the owner

Answered by the owner on 2026-12-20:

- Window after revocation: accepted for object storage.
- Limits and the allow-list: proposed defaults accepted.
- Abandoned uploads: 24 hours.
- Backup consistency: verify each reference and mark broken ones.
- Erasure: attachments fall under the deferred erasure decision.
- Scanner: ClamAV’s `clamd`, configured explicitly. Unscanned attachments need
  an explicit `scanner = "none"`.
- Scaling: one API process for now.

Still to confirm: nothing.

## Alternatives considered

- **Bytes through the engine for every backend.** Simpler for clients and checks
  every byte, but the API process holds large bodies. Object storage avoids this
  by taking the bytes directly, so only the local backend pays it.
- **Storage URLs supplied by the client.** Rejected. The engine would trust a
  caller-chosen location (threat model, ADR-0066).
- **Fail open when a configured scanner is down.** Rejected. A file that could
  not be scanned is treated as unsafe.
- **Opaque object IDs instead of digests.** Keeps files unlinkable across
  uploads. The cost is no free dedup and no built-in integrity check on read.
  Not chosen, because the grant check protects access and the digest is only a
  name.
- **Built-in scanner.** Rejected. It would add a dependency and a malware
  signature update process to the engine. `clamd` keeps that out.
- **HTTP wrapper in front of `clamd`.** Rejected for now. It adds a service to
  build and run, for no gain in a single-deployment setup. Revisit if the
  scanner must move to another host or change.

## History

- 2026-12-20: Proposed. Draft for review.
- 2026-12-20: Owner answers recorded. Local filesystem backend and digest-named
  storage added. Scanning and the window decided. Still Proposed.
- 2026-12-20: Scanner made external and optional. Single API process assumed.
  Still Proposed.
- 2026-12-20: Scanner set to ClamAV `clamd`, speaking its own protocol.
  Unscanned attachments require `scanner = "none"`. Still Proposed.
- 2026-12-20: Accepted by the owner.
- 2026-12-20: Superseded by ADR-0082. The owner chose links to external
  documents. The store and scanner code from `9416357` is removed from the tree.
