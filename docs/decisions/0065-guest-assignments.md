# ADR-0065: Guest participation in one assignment

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/auth.md`, `docs/api.md`,
  `docs/threat-model.md`
- **Date:** 2026-12-17

## Context

An external reviewer may need to submit work once without joining Prozesswerk.
Ordinary task links require login (ADR-0019). Giving a guest access to a whole
activation would let them act on a replacement assignment after reassignment.

## Decision

The process designer must explicitly allow guests on the step. Only a named
individual can receive a guest assignment, never a group. Each assignment binds
one guest actor to one activation. That binding is immutable. Reassignment ends
it and creates a new assignment, even if the email address stays the same.

The email address is for delivery only. The engine neither creates an account
nor looks up, links or merges identities by email (ADR-0002). Events record the
guest actor and assignment. They attest to possession of the invitation, not the
identity of the person who used it.

1. Generate an opaque invitation with at least 256 bits of cryptographically
   secure randomness. Store only its SHA-256 hash with the assignment reference,
   expiry and use state.
2. Email a direct link to the guest interface with the secret in the URL
   fragment. Never put it in a path, query, redirect or log. The interface reads
   the fragment into memory and immediately removes it from the current browser
   history entry. The page makes no third-party requests and sets
   `Referrer-Policy: no-referrer`.
3. Opening the page does not redeem the invitation. Only after the visitor
   explicitly chooses to continue does the interface send the secret in a POST
   body. The engine checks that the invitation is unused, unexpired and valid
   for the current assignment. It consumes it and creates a session in one
   transaction. Only one exchange can succeed.
4. Return a short-lived session in a separate `Secure`, `HttpOnly` cookie. On
   every request the engine checks the session expiry, revocation, exact
   assignment and current activation state. Reassignment, closure, a revert past
   the step or administrative revocation invalidates both outstanding
   invitations and sessions. A retry or reopening never restores access.

The guest can read the assigned task and submit work for that assignment only.
Keep the usual form and submission rules. Return 404 for other task IDs. Guest
requests must not inherit privileges from a signed-in account or fall back to
it. A guest session grants no account, group, dashboard, run, history,
notification or WebSocket access. For a sibling interface, apply the origin
checks in ADR-0064.

## Consequences

This is a narrow exception to the ordinary link rules in ADR-0019 and ADR-0047.
The fragment keeps the secret out of the initial HTTP request. A scanner that
follows the link with GET cannot consume it. Anyone who obtains a forwarded or
leaked invitation can still redeem it first. Steps that require proof of
identity must not use guest participation.

## History

- 2026-12-17: Accepted.
