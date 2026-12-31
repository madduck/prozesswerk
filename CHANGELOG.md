# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Every signed-in user can read the BPMN of a deployed definition at
  `GET /api/v1/definitions/{id}/xml`, so the run and task pages can draw the
  process. The bundle stays with designers and administrators (ADR-0137).
- At INFO, the server no longer logs each WebSocket `connection open` line.
  It logs at DEBUG instead, which `--log-level debug` shows.

### Fixed

- Starters can read the start form values they wrote. `GET /runs/{id}/deliverables`
  and `pwk runs deliverables` previously left them out (ADR-0111).

## [0.2.0] - 2026-12-29

### Added

- At INFO, the server logs each sign-in and each change request with the user
  who made it, for example `<user id> POST /api/v1/auth/logout -> 204`. Reads,
  token refreshes and device-login polls are not logged.
- At INFO, the server logs each escalation and each delivered webhook
  notification, and when the background watch and webhook consumer start and
  stop.
- Run the engine, its migrations and PostgreSQL from one Compose file,
  `deploy/compose.yaml`.
- `env.example` lists every environment variable. For production, copy it to
  `deploy/.env` and change the values.
- Commands `pwk_migrate`, `pwk_db`, `pwk_run_tests`, `pwk_check_stories` and
  `pwk_sso` for a development checkout. They work in an editable install only.
  `pwk_run_tests` runs the suite on a temporary database named after the project
  and the branch.

### Changed

- At INFO, the server no longer logs each WebSocket connection from Uvicorn,
  or each request to the identity provider.
- Renamed the environment variables. The old names have no alias, so the engine
  ignores them. Rename them when you upgrade (ADR-0136):
  - `PWK_ORIGIN` becomes `PROZESSWERK_ORIGIN`.
  - `PWK_DB_PASSWORD` becomes `PROZESSWERK_DB_ADMIN_PASSWORD`. The migrator,
    runtime and reader passwords become `PROZESSWERK_DB_MIGRATOR_PASSWORD`,
    `PROZESSWERK_DB_RUNTIME_PASSWORD` and `PROZESSWERK_DB_READER_PASSWORD`.
  - `PWK_DB_NAME`, `PWK_DB_HOST` and `PWK_DB_OPTIONS` become
    `PROZESSWERK_DB_NAME`, `PROZESSWERK_DB_HOST` and `PROZESSWERK_DB_OPTIONS`.
  - `PROZESSWERK_SESSION__SIGNING_KEY` and `PROZESSWERK_SESSION__SESSION_TTL`
    become `PROZESSWERK_SESSION_SIGNING_KEY` and `PROZESSWERK_SESSION_TTL`.
  - `PROZESSWERK_AUTH__LOCAL_ENABLED` and
    `PROZESSWERK_AUTH__PASSWORD_MIN_LENGTH` become
    `PROZESSWERK_LOCALAUTH_ENABLED` and
    `PROZESSWERK_LOCALAUTH_PASSWORD_MIN_LENGTH`.
  - `PROZESSWERK_AUTH__BROWSER_ORIGINS` becomes `PROZESSWERK_BROWSER_ORIGINS`.
  - The separate `PROZESSWERK_AUTH__LIMITS__PER_USERNAME`, `…__PER_IP` and
    `…__WINDOW` variables become one JSON value in
    `PROZESSWERK_LOCALAUTH_LIMITS`, with the keys `per_username`, `per_ip` and
    `window`.
  - `PROZESSWERK_FEDERATION__PROVIDER__CLIENT_ID` becomes
    `PROZESSWERK_OIDC_CLIENT_ID`. The other `PROZESSWERK_FEDERATION__*` names
    become `PROZESSWERK_OIDC_*`, such as `PROZESSWERK_OIDC_ACTIVE_KEY`.
  - `PROZESSWERK_SECRETS__ACTIVE` and `PROZESSWERK_SECRETS__KEYS` become
    `PROZESSWERK_WEBHOOKS_ACTIVE_KEY` and `PROZESSWERK_WEBHOOKS_KEYS`.
- Until single sign-on and webhook keys are renamed, they stay off. If local
  login is off as well, the server refuses to start.
- The session lifetime defaults to one week, not one day. Existing sessions keep
  their expiry.
- The active key variables, `PROZESSWERK_OIDC_ACTIVE_KEY` and
  `PROZESSWERK_WEBHOOKS_ACTIVE_KEY`, are needed only while a key ring holds
  several keys. A ring with several keys and no active one stops the server at
  startup.
- `PROZESSWERK_ORIGIN` must match the public origin exactly. The engine refuses
  to start otherwise, where it used to disable live updates only.
- Local account limits default to 5 failed logins per username and 30 per
  address in five minutes.
- The engine logs plain lines in the form `LEVEL logger message`, at the level
  of `uvicorn --log-level`.
- The wheel no longer contains the `scripts` package. Its commands work in an
  editable install only.
- A development database created before these changes keeps its old passwords.
  Remove its volume with `down -v`.

### Removed

- `PROZESSWERK_AUTH__WEBSOCKET_ORIGINS`, replaced by `PROZESSWERK_ORIGIN`.
- `PWK_DB_CONTAINERS`, replaced by the Compose profile `database`.

### Fixed

- Compose ignored several engine settings, such as `PROZESSWERK_BROWSER_ORIGINS`
  and `PROZESSWERK_LOCALAUTH_PASSWORD_MIN_LENGTH`. It now passes all of them.
- `PROZESSWERK_DB_PORT` applies everywhere, including inside the PostgreSQL
  container. The engine refuses a database host with a port, and database
  options without a leading `?`. It used to drop those options silently.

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
