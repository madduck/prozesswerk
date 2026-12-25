# ADR-0114: Designers read a directory of logins and groups

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

A process names its participants by username, OIDC subject and provider, or by
group name. The process editor takes these as free text. Designers, who write
most processes, cannot list the people and groups that exist. `GET /users` and
`GET /groups` are for administrators only, and `GET /users` does not return a
login identifier, so the editor could not produce a valid reference from it.

## Decision

`GET /api/v1/directory` returns every active login, with its provider, subject,
display name and status, and every group name. Designers and administrators may
read it. `include_inactive=true` adds deactivated accounts; the default is
false. The response carries no email, session or credential data.

The response is not paged. Deployments are small enough for one list, and the
editor filters it in the browser. This is a shortcut, and a deployment with
thousands of logins should page it (ADR-0100).

## Consequences

Designers can see every username and group name. They cannot see anything about
how a person signs in. The editor offers existing names, so a typo cannot reach
deployment, which already rejects an unknown participant.

The response grows with the number of logins. The list is also a new read path
for designers, so it needs the same care as the other designer reads.

## History

- 2026-12-25: Accepted.
- 2026-12-25: Each group lists its members' logins, so a designer can fill a
  people list from a group. Deactivated members follow the same flag.
- 2026-12-25: `pwk directory list` added, with the same flag. The route no
  longer has a CLI exemption.
