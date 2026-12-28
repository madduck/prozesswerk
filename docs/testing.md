# Test strategy

Status: draft. Written against PostgreSQL only (ADR-0053). The aim is that every
behaviour in the specs has a test, every test runs without a network, and every
example process is a golden record that can be reviewed.

## Principles

- **Real database.** Tests run against PostgreSQL in a container. No mocks of
  the database, and no SQLite stand-in. The transactional guarantees are the
  thing under test.
- **Deterministic time.** Tests inject a clock. Nothing sleeps. A timer or
  deadline is fired by advancing the clock.
- **No live services.** The identity provider is a mock with a generated JWKS
  key. The SMTP relay and webhook receivers are local test doubles. No test
  reaches the internet.
- **Traceable.** Each test that covers a user story is marked with it. Release
  verification requires tests for every active story (ADR-0059).
- **Coverage.** 100% statement and branch coverage, as `AGENTS.md` requires.
  Exclusions are justified one by one.

## Levels

### Unit

Unit tests cover all pure logic, with no database. Coverage is a floor, not
evidence: 100% statement and branch coverage shows that code ran, not that it
behaves correctly. The behavioural weight sits in the golden runs and the story
traceability below. Unit tests make the rest of the suite cheap to run and quick
to diagnose.

Pure logic includes:

- CEL helper functions: `one`, `majority`, `all`, `count(n)`, `percent(p)`,
  `min(a, b)`, including the round-up of `percent` and the deploy-time rejection
  of `count(0)` and `percent(101)`.
- Actor resolution from declared participants, including the empty group and
  inactive person failures.
- Email placeholder checks and header folding (T-17).
- Routing from outcomes; the deploy check that every outcome has a flow.
- Retry schedule arithmetic, with jitter bounded to 10 per cent.
- Standard Webhooks signing and the five-minute timestamp window.
- The private-address check, applied to resolved addresses (T-21).

### Integration

Against PostgreSQL, through the application's service layer. The tests start a
PostgreSQL container with testcontainers. The server listens on a Unix socket in
`/pwk`, so no host port is published. If the engine's socket is not the default,
set `DOCKER_HOST`. If the engine cannot run the Ryuk clean-up container, set
`TESTCONTAINERS_RYUK_DISABLED=true`.

Without Ryuk, a test run that is killed can leave its container behind. Remove
it with `docker rm -f`.

Without containers, set `PROZESSWERK_TEST_DATABASE_URL` to use the
[development database server](repository-setup.md#use-the-development-database-server).

The integration tests check:

- Every event type is written with its payload and sequence number, in one
  transaction with its projection changes.
- Concurrent writers to one run serialise; the second writer waits or fails
  cleanly.
- The partial unique index: one open activation per step per run; one live task
  per actor per activation.
- The application role cannot update or delete events, the system log or data
  records. Test the runtime login directly, including attempts to truncate the
  tables, read form values or switch to the data reader role. Test redaction
  separately when the authorised deletion path is available.
- Enqueue inside the event transaction: a rollback removes both the event and
  its job (the PgQueuer check in `tests/integration/test_pgqueuer.py`).
- Kill a worker after its handler receives a job. Another manager must finish
  the same job with its original payload after heartbeat expiry.

### Golden runs

The main test of the engine (ADR-0057). Each golden run is a Python test in
`tests/golden/`, and it reads the process bundle from `examples/`:

```python
@pytest.mark.story("US-RUN-13")
def test_team_signoff_runs_to_completion(process):
    run = process.deploy("team-signoff", groups={"Finance": ["mary", "ben"]})
    run.start(by="jane", at="09:00")
    run.task("draft").act(by="jane", at="09:10", choice="count", summary="...")
    ...
    assert run.trace() == snapshot([
        {"at": "09:00", "type": "RunStarted", "actor": "jane"},
        ...
    ])
```

- The trace is JSON-shaped: a list of event dicts, in order, each with its time.
- The state is a dict of activations and tasks.
- A changed trace fails with a dict diff. An intended change is reviewed with
  `pytest --inline-snapshot=review` and accepted with `--inline-snapshot=fix`.
  Either way it shows in the pull request.

In the fixture, `choice="count"` records Jane’s delivery, not a vote. Test the
same dependencies with a different group name. The first member to sign off
finishes the shared step. Neither parallel branch can finish the other. Only
after both finish can the last actor submit the deliverable. Test voting rules
in separate cases (ADR-0062).

Golden runs to write first, from the specs:

1. **Team sign-off** (US-RUN-13): written in
   `tests/golden/test_team_signoff.py`.
2. **Majority quorum:** five actors, completion on the third `count`. Covered by
   `tests/integration/test_majority.py`.
3. **Confirmation after quorum** (US-RUN-10): written in
   `tests/golden/test_committee_decision.py`.
4. **Veto at close** (US-RUN-29): written in
   `tests/golden/test_proposal_review.py`.
5. **Proxy vote:** the owner votes for an unavailable actor, with a reason;
   refused where `ownerAsActor` is `forbid`.
6. **Forced advance:** the owner closes below quorum, where allowed; refused
   otherwise.
7. **Revert and reopen** (US-RUN-08): written in
   `tests/golden/test_team_signoff_reverts.py`. Earlier answers are covered by
   `tests/integration/test_reverts.py`.
8. **Revert past a `reversible="false"` service step**, which must be refused.
9. **Service retry:** two retryable errors, then success.
10. **Service exhaustion with a route:** the `onExhausted` target runs.
11. **Service exhaustion with no route:** the run parks, retries at the park
    interval, and resumes when the call succeeds.
12. **Unknown outcome:** a crash between start and outcome; the run parks with
    `OutcomeUnknown`; reconciliation supplies the result.
13. **Routing with no route:** the run parks with `NoRouteAvailable`.
14. **Escalation** (US-DES-04): written in `tests/golden/test_expense_claim.py`.
    Due dates that close a vote are in
    `tests/golden/test_committee_decision.py`.
15. **Reassignment:** an actor outside the declared set is refused.
16. **Late joiner:** a person added to a group after a step opened is not added
    to that step.

### Replay

- Each golden run's trace is replayed from its events alone. The rebuilt
  projection equals the stored one.
- Replay with a redacted data record stops with a clear error naming the missing
  record. It must not guess (ADR-0013).
- Replay must not read the wall clock or call a service. A test replaces both
  with failing doubles.

### Process conformance

For the BPMN subset (ADR-0015):

- Each element outside the subset is rejected at deploy, with its location.
- Each allowed element is accepted.
- Parallel join and exclusive gateway behaviour matches the golden runs. These
  tests come from the SpiffWorkflow spike, which is the first implementation
  task.

### Authentication log checks

Capture INFO logs during real HTTP login, refresh and reuse, and during refresh
against the mock identity provider. Confirm the capture contains request records
before checking that passwords, hashes, tokens and credentials stay out of the
logs (T-13, T-30). Check proxy logging separately at deployment.

### API and CLI contract

- The route list is read from the application's OpenAPI description. Every route
  either has a CLI command or appears in the exemption list with a reason. The
  test fails on any other route (ADR-0012).
- CLI commands run against the real application through the API test transport.
  The transport must be confirmed for `httpx2` before this test is written
  (ADR-0010).
- Responses match the documented shapes: problem details carry `type`, `title`,
  `status` and `fields` where validation applies.
- Idempotency: a repeated `Idempotency-Key` returns the first response and
  records nothing new.

### Authentication

The cases listed in `docs/auth.md`, against the mock identity provider. Includes
the refresh-token reuse case, the local-login timing and response parity, the
`?all=1` chooser, and the `Origin` check on cookie-authenticated WebSocket
upgrades.

### Security

One test or group of tests for each threat in `docs/threat-model.md`, named by
its identifier (`test_t21_webhook_redirect_is_not_followed`, and so on). These
cover:

- Non-actors get `404` on a task (T-01).
- Proxy refused for `forbid`, allowed for `allow` (T-04).
- Header folding (T-17).
- Private webhook addresses refused on save and at delivery, and redirects not
  followed (T-21).
- Replayed webhook timestamps refused (T-22).
- Secrets encrypted at rest and not returned after creation (T-23).
- Form values never in a template or payload (T-25).
- Bundle containing a URL refused (T-18).
- Entity expansion and external entities refused in BPMN (T-15).
- Oversized request bodies refused before parsing (T-07).
- Kickoff from undeclared people refused (T-20).

### Migrations

- Upgrade from the previous head to the new head, on a database holding example
  data.
- The schema matches the models: no drift between migrations and the code.
- A downgrade that would drop data refuses while the data exists, and runs when
  the data is absent (ADR-0099).
- The application role's grants match the specification.

### Operations

- Backup and restore drill, as a scripted test: restore a snapshot, replay one
  golden run, compare.
- Health endpoints: `/healthz` is alive; `/readyz` reports migrations not at
  head.
- Key rotation: a ciphertext written under the old key still decrypts after
  rotation, and re-encryption moves it to the new key.

## README review

Before release and whenever a change affects users, review the top-level
[README](../README.md):

1. Compare current capabilities and limits with passing integration and golden
   tests. Keep planned features separate. A story marker alone does not prove a
   feature works.
2. Compare commands with `uv run prozesswerk --help` and the relevant subcommand
   help. Compare routes with the running server’s `/openapi.json`. The API
   reference also contains planned routes.
3. Check prerequisites against `pyproject.toml` and the deployment instructions.
   Follow the links and run any affected example tests.
4. Correct affected sections in the same commit. Link to detailed instructions
   instead of copying feature lists, test counts or migration numbers.

## Traceability

Each user story has an identifier (`US-RUN-02`). Tests that cover a story carry
it as a marker. During development, remove its ID from
`tests/pending-stories.txt` in the same commit as the first test. Never add IDs.
The check rejects new gaps, unknown markers and obsolete entries.
`tests/golden/conftest.py` deploys the actual example and reads the event log,
assignments and stored form values in fresh sessions. The HTTP test in
`tests/integration/test_work_api.py` uses a new app per request, the reverse
parallel order and a different group name. It races both signers, retries a
submission concurrently and checks that a new version cannot move a live run.

Before release, run `uv run python scripts/check_stories.py --release` and the
full suite. The release check rejects missing markers and explicitly skipped
story tests. Review the assertions against each story’s acceptance criteria.

## Fixtures

- Clock, identifiers and random values are injected and seeded.
- Each test creates its own database schema, or a transaction it rolls back.
- Example runs are the only shared fixtures, and they are read-only.

## Open questions

- Whether the golden examples should be generated from the spikes, or written by
  hand from the stories. Written by hand, so the spikes are checked against the
  specification rather than against themselves (ADR-0057).
