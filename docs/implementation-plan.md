# Build plan

The first release target is one team sign-off that survives a restart. Start
with the existing example and its expected trace. Do not build a second engine
for the tests. This plan proposes an order of work. The decisions in
`docs/decisions/` remain authoritative.

## Decisions before implementation

1. **Identity provider refresh.** `auth.md` defines an opaque engine token, then
   asks the engine to exchange a token at the provider. The provider cannot
   redeem an engine token. A SHA-256 digest cannot recover the provider token.
   Decide whether to allow encrypted, server-only storage for provider refresh
   tokens or require a new login. I recommend a separate encrypted credential
   with key rotation and deletion on revocation. This requires an explicit
   change to the token storage rule. Keep engine refresh tokens hash-only.
   Retain spent digests until session expiry so reuse identifies the session.
   Test concurrent refresh and provider token rotation before exposing login.
2. **Example validity.** `processes.md` requires forms and explicit outcome
   routes. The example omits three forms and the task flow outcomes. Finance
   offers a veto without permission or a veto route. I recommend explicit empty
   object forms, explicit `ok` routes and a count-only Finance step. Test veto
   in a separate example. Agree the route syntax before changing the bundle.
   Keep both existing snapshots intact.
3. **Vote vocabulary.** The projection text in `data-model.md` counts `approve`
   and `block`. The column and ADR-0040 use `count` and `veto`. Use the latter.
   A veto changes the outcome, not the reason for closure. Agree on `manual`
   versus `manual_close` before the first event migration. Specify what happens
   when all actors submit `note` and the round has no deadline or closer.
4. **Queue health.** ADR-0030 assumes every active run has a pending job. A run
   can wait for Jane without a deadline after all notifications finish. That
   state needs no worker. I recommend checking outstanding scheduled work
   against jobs, not checking every active run. Review US-SVC-05 before changing
   the command. Transactional enqueue alone cannot prove recovery after a worker
   crash.

## Build order and exit tests

1. **Finish the dependency checks.** Run the PostgreSQL tests with Docker and
   local test images. Require both the commit and rollback cases in ADR-0020. If
   either fails, revisit ADR-0030 before writing queue code. Finish the CEL
   safety and deployment checks in ADR-0056. Repeat the four SpiffWorkflow
   probes with real conditions. Reject unsupported expressions without falling
   back to Python. Keep the recorded decisions for replay.
2. **Establish identity and access.** Build migrations, local administrator
   bootstrap, sessions, provider login, group sync and device login. Cover
   US-AUTH-01–05 and US-OPS-02 with a mock provider. Test token reuse,
   revocation, local group preservation and WebSocket expiry. Start the API and
   CLI coverage check here (US-OPS-01). Add each route with its command or a
   reviewed exemption. ADR-0010 records the working test transport.
3. **Deploy one immutable definition.** Begin with US-DES-01–03 and US-DES-08.
   Validate the archive, XML, declared actors, forms and routes before passing
   the graph to SpiffWorkflow. Test invalid bundles as well as team sign-off. A
   new deployment must not change a running instance.
4. **Complete team sign-off.** Start with US-RUN-13, US-RUN-01–02 and US-DIS-04.
   Write events, projections and required jobs in one transaction. Run both
   parallel completion orders. Verify that only the assigned people see tasks,
   Ben’s task closes, and Emily cannot submit early. Race the Finance actors and
   repeat a request with the same idempotency key. Expect one transition.
   Rebuild the projection from the pinned definition and log after each step.
   Compare it with stored state. Prohibit clock, network and directory reads
   during replay. Test redaction and database grants here (US-AUD-01–05).
5. **Extend rounds and recovery.** Write golden runs 2–8 and 13–16 from
   `testing.md` before implementing each behaviour. Include confirmation, proxy
   restrictions, veto, forced advance, reassignment, late membership, timers,
   reverts and irreversible steps. Check that the actor set stays fixed for each
   activation. Test new activation IDs after a revert.
6. **Exercise workers and delivery.** Cover US-SVC-01–07 and US-NTF-01–06 with
   the corresponding design stories. Run golden cases 9–12. Stop a worker
   between a service call and its recorded result. Require reconciliation
   instead of a blind retry. Test notification privacy, webhook restrictions,
   retention and key rotation with local doubles.
7. **Finish discovery and operations.** Cover run search and definition preview.
   Scope browser authoring separately with the interface design (US-DIS-03).
   Restore a backup and replay a completed run. Check readiness with migrations
   behind head. Require every active story, the threat tests, API and CLI
   parity, and 100% statement and branch coverage before release.

## Verification

Use `uv sync --locked` in the worktree. Run
`uv run pytest tests/unit  tests/contract --no-cov` for the isolated dependency
probes. Run `uv run pytest tests/integration --no-cov` for the database checks.
These focused commands do not replace the full checks.

Run `uv run pre-commit run --all-files`, `uv run pytest --cov-fail-under=100`
and `uv build` at each checkpoint. The story check counts markers, not satisfied
acceptance criteria. Review each story against its assertions. Do not mark an
unrelated test to make the count pass.
