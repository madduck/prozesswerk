# ADR-0118: An account holds its owner’s language

- **Status:** Accepted
- **Specs:** `docs/api.md`, `docs/auth.md`, `docs/user-stories.md`
- **Date:** 2026-12-25

## Context

Werkbank keeps the chosen language in the browser, so the choice does not follow
a person to another browser. The engine will also need it once it sends text to
people, for example in email. It cannot rely on a value whose format each
interface defines for itself.

## Decision

- `user.locale` holds one language, or null when the person has made no choice.
- `PUT /api/v1/auth/me/locale` takes `locale`, a tag or null, and returns 204.
  It changes only the caller’s own account. `GET /auth/me` returns the value.
- The tag is a subset of BCP 47: a language, then an optional script and region,
  in their usual letter case (`de`, `de-CH`, `zh-Hant-TW`). Other forms
  return 422. The engine does not keep a list of supported languages, because
  bundles and interfaces decide what they translate.
- The route takes no `Idempotency-Key` and records no system event. Repeating it
  has the same effect, and the choice has no bearing on access.
- The identity provider’s `locale` claim is not read. A login would otherwise
  overwrite the person’s own choice.

## Consequences

Every interface can share one language. Nothing in the engine reads it yet:
translated labels and email text need locales in the bundle, which are deferred
(`docs/notes-to-future-self.md`). A reader must fall back when it does not
support the stored language.

## History

- 2026-12-25: Accepted.
