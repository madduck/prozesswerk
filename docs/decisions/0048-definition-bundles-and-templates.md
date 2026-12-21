# ADR-0048: Definition bundles and notification emails

- **Status:** Accepted
- **Specs:** `docs/processes.md`, `docs/data-model.md`, `docs/api.md`
- **Date:** 2026-12-13

## Context

A process sends emails to people, and the wording should travel with the
process. Designers need to write subjects and bodies. They do not need
conditionals, loops or filters, and a full template language adds a dependency,
a sandbox that must be trusted, and a render timeout to manage.

## Decision

A definition is a bundle: a folder, uploaded as a zip, containing
`process.bpmn`, a `templates/` folder and an `assets/` folder. The bundle is
hashed as a whole, stored as files, and immutable like any definition
(ADR-0014).

An email template is plain text with named placeholders, such as `{step_name}`.
Rules:

- A placeholder may name only a variable the step declares: run id, step name,
  deadline, or task id. Anything else, including form values, is rejected at
  deploy.
- There are no conditionals, loops, filters or expressions.
- Values are inserted as plain text. Nothing in a value is interpreted.
- Every template is checked at deploy: its placeholders are declared, and it is
  within the configured size.
- The body is UTF-8 plain text. Reserve braces for placeholders. Refuse HTML
  tags and literal HTTP and HTTPS URLs. The engine cannot distinguish interface
  URLs from other destinations. Fold CR, LF and CRLF in the rendered subject
  into CRLF followed by a space. Never fold the body as a header.

Limits are engine configuration (`BundleConfig`), not part of any definition:
`max_bundle_bytes` (default 5 MiB), `max_asset_bytes` (default 1 MiB),
`max_template_bytes` (default 64 KiB). Defaults are proposals until the first
deployment.

Rich rendering, such as HTML or layout, is done by the receiver of a declared
webhook (ADR-0049), not by the engine.

Check both the uploaded ZIP size and the sum of its uncompressed file sizes.
Accept stored or deflated regular files. Read them in memory, never by
extracting archive paths. Refuse encrypted entries, links, duplicate paths and
paths with empty, `.` or `..` components. Directory records are optional and do
not contribute to the hash. Empty template and asset folders may be absent.

## Consequences

No template engine, no sandbox to maintain, and no render timeout. The engine's
job is substitution and checking. A deployment that wants formatted email
declares a webhook and sends from its own renderer. Markdown with HTML parts,
which would add a parser and a sanitiser, is not in scope.

## History

- 2026-12-21: A plain BPMN body may be uploaded instead of a ZIP holding only
  `process.bpmn` (ADR-0088).

- 2026-12-16: The first deployment check accepts ordinary tasks assigned to
  slots, optional forms, single success edges and parallel gateways. The start
  rule must name a declared person or group slot of the same kind. The checker
  rejects unsupported extensions, conditions and template placeholders rather
  than ignoring them.

- 2026-12-15: Specify single-pass substitution, link checks and subject folding.

- 2026-12-15: Specify archive validation and expansion limits.

- 2026-12-13: Accepted.
- 2026-12-13: Limits are engine configuration:
  `TemplateConfig.max_template_bytes` (default 65536), `max_output_bytes`
  (default 262144), `render_timeout` (default 2 seconds), and
  `BundleConfig.max_bundle_bytes` (default 5 MiB) and `max_asset_bytes` (default
  1 MiB). Defaults are proposals until the first deployment.
- 2026-12-13: Rewritten. Jinja2 replaced by plain placeholder templates;
  render-time limit removed; HTML email deferred to declared webhooks.
