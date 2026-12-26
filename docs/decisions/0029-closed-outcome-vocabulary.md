# ADR-0029: Closed outcome vocabulary

- **Status:** Accepted. Amended by ADR-0127.
- **Specs:** `docs/processes.md`
- **Date:** 2026-12-13

## Context

An outcome with no route is a dead end, and a single bad routing rule once ended
a process that was merely incomplete. Routing must be checked before a
definition runs.

## Decision

Each task settles on one outcome from a closed set. User tasks settle on `ok`,
`veto`, `expired` or `forced`. Service tasks settle on `ok` or `exhausted`.
Boundary timers settle on `expired`. When `ok` is the only possible forward
outcome and there is one outgoing flow, the flow may omit its outcome. Otherwise
name each outcome explicitly. Returning to the previous step uses the revert
command (ADR-0038), not a backwards edge. A user step may also explicitly offer
`terminate` or `escalate`. Without `terminate`, only the owner may terminate the
run. Timers can still trigger escalation independently. Gateways route on CEL
conditions. The deploy validator requires a flow for every outcome a task can
produce, and rejects a definition that leaves one unrouted. A submission that
fails validation never settles a task (ADR-0032).

## Consequences

Silent dead ends are caught at deploy time. Adding an outcome requires an ADR,
because every routing table depends on the set.

## History

- 2026-12-26: Amended by ADR-0127: a gateway names the outcomes, and a block may
  lead back.
- 2026-12-16: Permit implicit success, distinguish return from forward routing
  and require explicit actor termination or escalation.

- 2026-12-13: Accepted.
- 2026-12-13: Added `forced` to the user task outcomes (ADR-0041). User task
  outcomes are now `ok`, `veto`, `expired` and `forced`.
