# ADR-0122: Where a browser goes when single sign-on fails

- **Status:** Accepted
- **Specs:** `docs/auth.md`, `docs/api.md`, `docs/threat-model.md`,
  `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

The browser itself visits `GET /auth/login` and `GET /auth/callback`. When
something failed there, for example because the person cancelled at the identity
provider, the engine answered with a JSON problem, and that was all the person
saw. The callback also required `code`, so it did not understand the error
response that a provider sends instead (RFC 6749, section 4.1.2.1).

The engine knows no interface (ADR-0047), so it cannot choose a page to show.
ADR-0005 asks for an ADR for each login parameter that changes behaviour.

## Decision

- `GET /auth/login` takes an optional `failure_to`. It follows the rules of
  `return_to`: a path, or an absolute URL on a listed origin. The engine checks
  it when login starts and stores it with the attempt.
- If sign-on then fails, the engine redirects to `failure_to` and adds
  `login_error` to its query. The value is one of these codes:
  - `cancelled`: the provider reported `access_denied`.
  - `refused`: the provider or the engine refused the sign-in, for example for a
    deactivated account.
  - `unavailable`: the provider could not be reached, or said that it cannot
    answer now.
  - `expired`: the attempt was more than ten minutes old.
- The engine never passes on text from the provider. The interface owns the
  words (ADR-0051).
- The callback accepts `error` in place of `code`. An error consumes the
  attempt, as a code does.
- Without `failure_to`, failures stay JSON problems. The same applies to a
  callback that belongs to no known attempt, because the engine then has no
  checked address, and to a malformed login request, which is a fault in the
  interface.

Rejected: showing the engine's own chooser with a message. It needs no
parameter, but people would leave the interface they came from.

## Consequences

An interface can explain a failed sign-in and offer the next attempt. The
parameter changes where the browser goes, and no check. A page that starts a
login can choose only destinations that `return_to` already allows.

`login_attempt` gains a nullable `failure_to` column (migration `0042`).

## History

- 2026-12-25: Accepted.
