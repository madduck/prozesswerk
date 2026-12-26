# ADR-0126: Defaults and fixed values in forms

- **Status:** Accepted. Supersedes the rule in ADR-0113 that the engine never
  supplies an omitted answer.
- **Specs:** `docs/processes.md`, `docs/api.md`, `docs/user-stories.md`
- **Date:** 2026-12-26

## Context

A designer wants fields that start with a value, fields whose value is the same
for every run, and fields that the interface folds away. Werkbank fills in
defaults in the browser. Under ADR-0113 the engine did not, so the same form
gave a different record when it was submitted from the CLI. A fixed value must
also be enforced on the server, because any client can send a different one.

## Decision

- A top-level property of a task or start form may carry `default`,
  `x-pw-read-only` and `x-pw-internal`.
- Deployment checks that each `default` fits its field. It is allowed only on
  `string`, `integer`, `number` and `boolean` fields, and not on `x-pw-person`
  fields. `x-pw-read-only: true` needs a `default` that is not `""`.
- On submission, a field that is missing from the data takes its `default`. This
  includes a relative date (ADR-0113), with the date stored on the activation,
  or the date of the request for a start form.
- An explicit null, `""` or `[]` means that the person cleared the field. It
  stays unanswered and does not take the `default`. A client that shows defaults
  must therefore send null for a field that was cleared.
- A read-only field cannot be cleared: a blank also takes the `default`. Any
  other value is refused with 422 and the field code `read_only`. The engine
  does not replace it, so a client cannot believe that it set the value.
- `x-pw-internal` has no effect on validation.
- Definitions deployed before this check can have a `default` that does not fit.
  Submission ignores it, and the field works as if it had none.

## Consequences

Every client stores the same record for the same answers. A required field with
a default no longer fails when it is left out. A client that leaves out a
cleared field, instead of sending null, gets the default back.

Runs that are already open get this behaviour too, if their definition has
defaults.

Deployment refuses some forms that it accepted before, such as a `default` on an
array or on a field that uses `$ref`.

## History

- 2026-12-26: Accepted.
