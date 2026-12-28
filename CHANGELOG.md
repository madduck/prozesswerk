# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-28

Initial release.

### Added

- Deploy BPMN process definitions as plain `.bpmn` files or as ZIP bundles. Each
  change creates a new version, and existing runs keep theirs.
- Validate a definition without deploying it, and archive or restore a process
  in all its versions.
- Start runs from the latest version, with optional start forms, and follow
  their steps, owners and waiting tasks.
- Checklists with individual tasks, shared tasks, parallel branches and optional
  forms.
- Steps that finish when one, a majority, a fixed number, a percentage or all of
  their people submit, with votes, abstentions and closing by hand.
- Form fields with defaults, fixed values, date suggestions, times and
  deliverables shared with other people.
- Revert a run to an earlier step, cancel it, and archive completed or cancelled
  runs.
- Replay a run to compare its stored state with the state rebuilt from its
  events.
- Signed CloudEvents webhooks with retries, declared per definition.
- Local accounts and OpenID Connect sign-in, with a command-line interface (CLI)
  `pwk` and a REST API.
- Show the version computed from git with `pwk --version`.

[Unreleased]: https://github.com/madduck/prozesswerk/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/madduck/prozesswerk/releases/tag/v0.1.0
