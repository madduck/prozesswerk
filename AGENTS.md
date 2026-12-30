# prozesswerk

Guidance for coding agents. `prozesswerk` is a process engine that coordinates
people through steps, like a team's shared to-do list with rules: tasks,
sign-offs, parallel work and final deliverables. Voting is one kind of step, not
the purpose. The engine provides a REST API and a CLI written in Python.

Priorities, in order: correctness and security of authentication, clarity of
code, then performance.

Specs are in `docs/`: `auth.md` for identity, sessions and the CLI login, and
`processes.md` for processes, retries and notifications. `user-stories.md` lists
the behaviour they must satisfy. Read the relevant spec before changing its
area. Decisions and their reasons are in `docs/decisions/`.

## Stack

- FastAPI. REST and WebSocket endpoints share dependency-injected auth.
- SQLModel on SQLAlchemy 2.0 and Pydantic. Drop to SQLAlchemy constructs where
  they are clearer, especially for group sync.
- Alembic for migrations. Every schema change ships with one.
- Authlib for the browser OIDC flow (authorisation code with PKCE).
- PyJWT: `PyJWKClient` for IdP tokens during login and refresh only; HS256 for
  engine tokens.
- argon2-cffi for password hashing.

## Document map

Read the relevant document before changing its area. Decisions and their reasons
are in `docs/decisions/`, indexed in its README.

- `README.md`: what users can do today, current limits and setup requirements.
- `docs/processes.md`: definitions, actors, quorum, votes, outcomes, retries,
  escalation, webhooks, reverts. The behaviour of runs.
- `docs/data-model.md`: tables, keys, constraints, and how events map to them.
- `docs/api.md`: every route, its caller, and its CLI command.
- `docs/auth.md`: identity, sessions, local accounts and the CLI login.
- `docs/operations.md`: deployment, configuration, secrets, backup, failure
  behaviour.
- `docs/testing.md`: test levels, golden runs, traceability.
- `docs/threat-model.md`: threats, their controls, and their tests.
- `docs/glossary.md`: the meaning of every term used in the specs.
- `docs/user-stories.md`: the behaviour each area must satisfy. IDs are stable.
- `docs/notes-to-future-self.md`: deferred items, triggers and next steps.

## Model work before decisions

- Start with the work, who can do it, what it produces and what depends on it. A
  shared to-do list with dependent tasks and deliverables is a complete process.
- Distinguish assignment from completion. One person, any member of a group,
  everyone or a required number of people can finish work without voting. A
  sign-off is not automatically a ballot. Use voting rules only when the
  definition asks people to vote (ADR-0062).
- Keep names and business rules in definitions and fixtures. Finance is an
  example group, never a built-in role, permission, default or code path.
- Use `tasks submit`, `TaskSubmitted` and `ActivationClosed` for submissions.
  Use `pw:completion` for work and reserve `pw:quorum` for voting. Test a
  process without votes before testing voting-specific cases.

## Engine rules

These apply to all code, in addition to the rules below.

- Engine code contains no user-visible text. Labels, outcome names in displays,
  email text and anything a person reads come from the process bundle
  (ADR-0051). Engine codes (`count`, `note`, `veto`, `ok`, `expired`, `forced`,
  `exhausted`) and event type names are the exception: they are the API
  contract, and they stay in English.
- Every story test carries a `story` marker with the story ID. During
  development, remove covered IDs from `tests/pending-stories.txt`. Never add
  IDs (ADR-0059). Before release, run `uv run pwk_check_stories --release` and
  the full suite. Every active story needs a passing test.
- Golden runs in `tests/golden/` are the acceptance tests for behaviour. Write
  the golden run before the code that makes it pass. Change an expected trace
  only with a reviewed snapshot update (ADR-0057).
- PostgreSQL is the only supported database. PostgreSQL-specific features are
  isolated in named modules, and each is listed in the notes file (ADR-0053).
- The two spikes (SpiffWorkflow, PgQueuer) run before any production code that
  depends on them. Record each result in its ADR (ADR-0015, ADR-0020).
- Time is injected. Nothing reads the wall clock in engine code; replay never
  does.

## Development

- Use `uv`: `uv sync --locked` to set up, `uv add` to add dependencies (with
  `--group dev` for tooling), `uv run` for project tools, `uv build` for
  distributions.
- Prefer existing dependencies and the standard library. Ask before adding
  runtime dependencies.

## Authentication rules

These are non-negotiable.

- Engine tokens are the only tokens the API and WebSockets accept. Never
  validate IdP tokens on a request.
- Verify engine tokens with HS256 only. Reject every other algorithm, including
  `none`.
- Key users on `(provider, subject)`, never on email. Never link identities by
  email.
- Authorisation reads group membership from the database, never from token
  claims.
- OIDC group sync replaces only `source = 'oidc'` memberships. Never touch
  `source = 'local'` rows.
- Unknown group names are ignored. `OIDCConfig.autocreate_groups` stays off
  unless explicitly enabled for a deployment.
- On the server, store engine refresh tokens only as SHA-256 hashes. Keep spent
  hashes until session expiry. Reuse revokes the session.
- Store provider refresh tokens only as separate encrypted server-side
  credentials for OIDC sessions. Rotate them and delete them on revocation or
  expiry (ADR-0058).
- Never put tokens in query strings. Cookie-authenticated WebSocket upgrades
  must pass the `Origin` allow-list check.
- `?all=1` changes only what the login page shows. It must not alter any check.
- Never log passwords or password hashes.
- Local accounts are created only by the admin CLI. No self-registration and no
  self-service password reset.

## Sessions and revocation

Revocation is checked at refresh. API and WebSocket requests validate the engine
token's signature, audience and expiry only. Revoking a session therefore takes
effect within the access token TTL (5 minutes). This is the accepted staleness
bound. Changing it requires updating `docs/auth.md` and this file together.

## Decisions and specs

- Record each decision that changes behaviour, data, dependencies or security as
  an ADR in `docs/decisions/`, using `TEMPLATE.md`. Do not restate its reasoning
  in specs or code comments.
- When a decision changes, update its ADR and add a History line in the same
  commit as the spec or code change.
- Deferred items, things to verify and bridges to cross later are tracked in
  `docs/notes-to-future-self.md`. Add to it when you defer something.
- User story IDs are stable (`US-<AREA>-<NN>`). Never renumber. Withdraw a story
  rather than deleting it. See `docs/user-stories.md`.
- Keep `docs/user-stories.md` in step with the behaviour. A story with no test
  is not done.
- ADR-0027 is a buy-first decision: we build on SpiffWorkflow until it becomes
  too costly to work with. If that happens, challenge the ADR. Record the cost,
  then evaluate the fallback director or alternatives before adding more
  workarounds.
- Implementation spikes are time-boxed. Their result is recorded in the relevant
  ADR before the code that depends on it is merged.

## Testing

- Use test-driven development for behavioural changes and bug fixes. Assert on
  observable behaviour. Keep fixtures deterministic.
- Run relevant tests during development, then the full suite. Load the settings
  of the development database first:

  ```sh
  uv run pre-commit run --all-files
  set -a; . ./env.example; set +a
  uv run --locked pwk_run_tests --cov-fail-under=100
  ```

- Maintain 100% statement and branch coverage. Justify each exclusion
  individually.
- Auth changes need tests for the cases listed in `docs/auth.md`. Use a mock
  OIDC provider with a generated JWKS key. Never test against a live IdP.
- Run the migration tests after any model change.
- Follow the `database-tests` skill in `.agents/skills/` for every test run that
  needs a database. `pwk_run_tests` creates a temporary database for the project
  and the branch, runs all migrations, runs the tests and drops the database. CI
  runs `uv run pytest`, which starts a container instead.
- In a sandbox, do not start, stop or restart the container engine or its
  service. If the development database does not answer, tell the user and report
  the database tests as not run. Do not stop or remove containers you did not
  start.
- The development database on port 15433 belongs to the agent. It runs from
  `deploy/compose.dev.yaml`, with the settings in `env.example`. The agent may
  delete its data with `down -v`, start it, migrate it, and seed it. Load the
  settings with `set -a; . ./env.example; set +a`. Never print or log passwords.
- Run migrations only with `uv run --locked pwk_migrate`. It reads the
  `PROZESSWERK_DB_*` variables from the environment. Compose does not migrate
  the development database.
- When you add, rename or remove an environment variable, update `env.example`
  in the same commit.
- Do not write passwords or other secrets to disk, including under `.dev/`.
  Compose and the scripts read them from the environment only. `env.example`
  holds public development defaults, never a real secret.
- Only `pwk_run_tests` sets `PROZESSWERK_TEST_DATABASE_URL`. Do not set it by
  hand or in CI, and never print or log it.
- Every other PostgreSQL server, including port 15432, is outside the agent's
  control. Do not start, stop, reset, or reconfigure it, and do not change its
  ports or data. If a step needs anything from it, stop and ask the user.
- Do not weaken checks, remove assertions, or mark regressions as expected
  failures. Report any check you did not run, and why.

## Logging

Operators read the server log to learn what happened, so write each line for
someone who was not there.

- Log every change of state at INFO, whether a person or a background job made
  it. Name the actor, the object and the result by ID. A background job names
  itself. Log after the change is committed, where the code can do so cheaply: a
  line must not claim a change that a rollback undid.
- Log a failure that an operator must act on at ERROR. Add a traceback only for
  an unexpected exception. Log a state an operator can fix, such as a feature
  that is off, at WARNING.
- Log nothing for a read, or for a timer tick that finds no work.
- Never log tokens, passwords, secrets, cookies, `Authorization` headers, query
  strings (OIDC callbacks carry codes), request or webhook bodies, or form data.
  Log IDs, states and reasons.
- Use `logging.getLogger(__name__)`, `%`-style arguments and a complete English
  sentence. These are diagnostics for operators, not user-visible text, so they
  are not in the process bundle.
- Keep third-party loggers quiet at INFO. If one logs per request, raise its
  level where the server is configured (`create_server`).
- Every new state change, background job or failure path adds its line in the
  same commit, and the tests assert it where the behaviour is not trivial. Add
  operator-visible lines to `docs/operations.md`.

## Implementation

- Keep changes focused. Do not refactor, reformat or upgrade unrelated code or
  dependencies. Flag them instead.
- Preserve public interfaces unless the task requires a change.
- Use relative imports within the package, and module-level imports. Ask before
  introducing exceptions outside tests.
- Use Google-style docstrings and type annotations for public functions.
- Keep message output separate from diagnostics. Make user-facing strings
  translatable.
- Keep HTTP and WebSocket handlers thin. Routes never parse tokens; they use the
  `current_user` dependency (REST) or its WebSocket equivalent.
- Update affected docs, docstrings and comments in the same change. Replace
  obsolete instructions and remove completed reminders. Do not keep old guides
  or add historical sections to explain edits. Git records past versions.
- Add changelog entries under `## [Unreleased]` in `CHANGELOG.md` as the work
  happens, in the same commit as the change. Use the Keep a Changelog sections
  (Added, Changed, Removed, Fixed) and describe what users and operators see,
  including renamed variables and their replacements. Skip changes they cannot
  see, such as tests and CI.
- Before committing a change to features, permissions, requirements, setup or
  examples, review `README.md` against the implementation. Follow the README
  review in `docs/testing.md`. Update affected claims and remove obsolete limits
  in the same commit. Do not present a spec, spike or planned route as working
  behaviour.
- Use British spelling and UTF-8 typography in prose, except where literal
  syntax or protocol requirements dictate otherwise.

## Command-line interface

- The CLI is a Typer application. Configuration comes from pydantic-settings: a
  TOML file in the platformdirs config directory, overridden by environment
  variables and then flags.
- The CLI calls the API over HTTP with `httpx2`. It has no direct database
  access, with two exceptions: `pwk admin bootstrap` and migrations.
- Request and response models live in `prozesswerk/schemas.py`, shared by routes
  and the CLI client. Do not duplicate them (ADR-0117).
- Every API route has a CLI command, or appears in the exemption list in the
  test suite with a stated reason. The test fails otherwise.
- Admin-only routes and commands require membership of the `Administrators`
  group.
- Store only the engine refresh token locally, in a file readable only by its
  owner (mode 0600). Never store IdP tokens or passwords.

## Sibling interface: Werkbank

The Svelte UI for this engine is Werkbank, at `../werkbank` (a separate
repository, mounted read-write). You may read and change it for work on this
engine, with these limits:

- Always work on a feature branch in a git worktree under
  `../werkbank/.worktrees/`, as described in the `make-worktree` skill. Never
  edit its `main` checkout.
- Werkbank's own `AGENTS.md` governs its code. The engine's API and rules govern
  the contract. Keep `src/lib/api/types.ts` in step with `schemas.py`.
- Werkbank consumes the API only (ADR-0047). Engine changes land here first,
  with their tests and docs, and Werkbank follows.

## Git and files

- Inspect the working tree and current branch before editing. Continue on the
  assigned branch, or create `feature/<short-name>` from `main`. Ask if
  ownership is unclear.
- Preserve unrelated changes and respect agent-managed worktrees.
- Keep each logical change, with its tests and docs, in one commit. Use
  scope-prefixed messages such as `auth:` or `docs:`, not Conventional Commits.
- Do not commit to `main`, push, merge or rewrite history without authorisation.
- Do not access credentials, `.env` files or unrelated local data. Do not edit
  generated artifacts, virtual environments or vendored dependencies.
