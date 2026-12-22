# ADR-0091: Oversight users receive run change notices

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/threat-model.md`
- **Date:** 2026-12-22

## Context

ADR-0072 sends change notices only for runs the caller started or takes part in.
Auditors and administrators can already list every run, so they had to poll to
follow activity across runs. The owner decided that oversight should see changes
as it sees runs.

## Decision

- A caller who is in `Administrators` or `Auditors` gets a notice for every run.
  The rule is the one `GET /api/v1/runs` already applies.
- Every other caller gets notices as ADR-0072 says: only for runs they started
  or are or were an actor on.
- The server checks the rule for each notice, as before. Membership changes
  apply from the next notice.
- A notice still holds only the run ID and its new `head_seq`. The other rules
  of ADR-0072 stay: no stored notices, rolled-back changes send nothing, close
  code `1012` on listener loss, and acceptance only once listening.

## Consequences

- An oversight socket carries a notice for every change in the system, so its
  traffic grows with total activity. Each notice costs that socket one
  membership query. Other sockets also run a participation query per notice. The
  database sends every notice to every listener, so the cost grows with the
  number of open sockets.
- Each socket still holds one database connection (ADR-0072).
- Auditors and administrators learn that a run changed and which run it is. They
  learn nothing about its content, which they could already read.
- Removing oversight takes effect at the next notice, not at token expiry.

Rejected: a separate all-runs stream for oversight. It needs its own endpoint
and a second permission path, and the owner preferred one rule.

## History

- 2026-12-22: Accepted. Amends the oversight clause of ADR-0072.
