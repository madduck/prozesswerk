# ADR-0082: Links to external documents on submissions

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/data-model.md`,
  `docs/threat-model.md`
- **Date:** 2026-12-20

## Context

A step sometimes needs a document that lives in another system, such as a
document management system (DMS) or a shared drive. Uploading copies of those
documents into Prozesswerk would duplicate them and make the engine a file
exchange service. The owner does not want that.

ADR-0081 proposed storing uploaded files in the engine, with a local store, a
ClamAV scan and grant-checked downloads. Its need is now doubtful, so it is
superseded by this ADR. Its code is not kept in the tree. The commit `9416357`
on branch `docs/attachments-adr` holds the store, scanner and config if they are
ever needed again.

## Decision

A submission may carry a link: a URL that points to a document in an external
system. The engine stores the URL as text. It never fetches, opens, scans or
copies the target.

**Form declaration.** A link is a string field in the JSON Schema form, using
the standard `"format": "uri"`, with no custom marker. Every `uri` field gets
the checks below. The existing deploy-time rules already require `maxLength` on
every string (`processes/forms.py`), so the length bound is set by the designer.
The engine adds these checks at deploy and at submission, whatever the schema
says:

- The scheme must be `https`. A stored link is later shown as a clickable
  target, so `javascript:`, `data:` and plain `http:` must be refused.
- No user information (`user:password@host`), no whitespace and no control
  characters.
- A host is required.

The JSON Schema library’s default format checker does not check `uri`. It
accepts `javascript:alert(1)` as a URI. The engine must run these checks itself,
and must not rely on `format` alone.

A field that is not a link is not affected.

At deploy, a link field must have the type `string`, and any `default`, `const`
and `enum` values must pass the checks. Definitions deployed earlier are not
checked again when they are read.

**Reading.** `GET /runs/{id}/deliverables` returns `links`, which names, for
each step, the top-level fields returned that hold a link. It repeats the checks
on the value, because values stored before the checks existed may not pass. A
client therefore needs neither the form nor its own rule to decide.

**Access.** Links are form data. The same field grants apply as for text
(ADR-0066). The engine does not check whether the recipient can open the target.
That depends on the external system.

**Entry.** The engine does not help with entry. The interface may offer paste
detection, recent links or host hints. Those features are the interface’s
choice, and they are not in the engine’s contract.

**Display.** The interface renders a link only when the scheme is `https`. It
opens links with `rel="noopener noreferrer"`. Any other scheme is shown as text
without a link.

**Logs and events.** A link value is form data, so it stays out of logs and the
event log details, like other submitted values.

## Consequences

The engine has no storage, no scanning, no size or media-type limits and no
cleanup job. Most of ADR-0081 disappears.

The engine cannot tell whether a document still exists, is unchanged or can be
read by the recipient. A link can break, or outlast the access to its target.
Designers who need a fixed document must record its version or digest in a
separate text field.

A malicious `https` link can still point at a phishing page. The interface must
show the host, and the process owner must trust the designer’s link fields.

## Alternatives considered

- **Store files (ADR-0081).** Needs storage, a scanner, grants on downloads and
  cleanup. It turns the engine into a file exchange service. Rejected for now.
- **Let the engine fetch and check the target.** Adds outbound requests from the
  server, with all the risks of server-side fetches. Rejected.
- **Allow `http` links.** Simpler for old internal systems, but it sends the
  link over an unencrypted connection. Rejected. A deployment that really needs
  `http` must change this ADR.

## History

- 2026-12-25: Built. Deliverables name the link fields. A backslash is refused
  too, because browsers read it as a slash.
- 2026-12-20: Accepted. Supersedes ADR-0081. The store, scanner and config from
  `9416357` on branch `docs/attachments-adr` are removed from the tree.
- 2026-12-20: The owner chose the standard `format: "uri"` over a custom marker.
  Designers who need another scheme later must come back to this ADR.
