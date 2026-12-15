# Build plan

The first release target is one team sign-off that survives a restart. Start
with the existing example and its expected trace. Do not build a second engine
for the tests. This plan proposes an order of work. The decisions in
`docs/decisions/` remain authoritative.

## Decisions for the team sign-off milestone

These are proposals, not changes to the accepted decisions or the golden runs.

1. **Example validity.** `processes.md` requires forms and explicit outcome
   routes. The example omits three forms and the task flow outcomes. Finance
   offers a veto without permission or a veto route. I recommend explicit empty
   object forms, explicit `ok` routes and a count-only Finance step. Test veto
   in a separate example. Put `<pw:outcome code="ok"/>` inside each outgoing
   task flow’s `extensionElements`. Keep both existing snapshots intact.
2. **Vote vocabulary.** The projection text in `data-model.md` counts `approve`
   and `block`. The column and ADR-0040 use `count` and `veto`. Use the latter.
   A veto changes the outcome, not the reason for closure. Use `manual_close`
   consistently for the reason. If every actor can cast a final non-counting
   vote, require a deadline or an authorised closer. Otherwise the round can
   become impossible to complete. Do not silently treat a note as approval.
3. **Person slots.** A username identifies a local account, but an OIDC subject
   is unique only within its issuer. Prefer resolving an explicitly scoped
   identity to a stable engine user ID at deployment. Treat the example’s bare
   usernames as local. Never bind a slot by email. This requires named people to
   have signed in or been provisioned before deployment.
4. **Form validation.** Approve `jsonschema` for server-side validation. Use
   JSON Schema 2020-12 with local references only. Reject external references
   and constrain string and array sizes. Do not invent a partial validator.
5. **CEL safety.** Approve an investigation using `protobuf` and official CEL
   descriptors to inspect `cel.expr.CheckedExpr` from `Expression.serialize()`.
   Confirm descriptor provenance and packaging before adopting it. A native
   iteration limit does not bound expression depth (T-16).
6. **Bundle limits.** Confirm the proposed limits before deployment: 5 MiB for
   both the ZIP and its expanded contents, 1 MiB per asset and 64 KiB per
   template (ADR-0048).

## Independent decisions

1. **CLI loopback fallback.** The current specification has the engine redirect
   to the CLI, while ADR-0011 registers the loopback address at Authentik.
   Prefer registering only the engine’s fixed callback with the provider. The
   engine can issue a single-use exchange code bound to a CLI verifier and an
   exact loopback port. This keeps provider credentials out of the CLI.
2. **Queue health.** ADR-0030 assumes every active run has a pending job. A run
   can wait for Jane without a deadline after all notifications finish. That
   state needs no worker. I recommend checking outstanding scheduled work
   against jobs, not checking every active run. Review US-SVC-05 before changing
   the command. The worker recovery probe verifies redelivery of an existing
   job, not whether a job should exist.
3. **Administration.** Decide how to provision local groups such as `Designers`
   and protect the final active administrator from removal or deactivation.
   Prefer explicit group creation over creating a group on a spelling mistake.
   Keep provider group creation off by default. Local changes must never delete
   provider memberships.
4. **Maintenance.** Approve a separate cleanup role with narrow permissions to
   remove expired credentials, sessions, counters and receipts. Avoid giving the
   API unrestricted delete access to these tables.

## Build order and exit tests

1. **Finish the dependency checks.** The PostgreSQL commit and rollback tests
   and the worker crash recovery probe pass (ADR-0020). Finish the CEL safety
   and deployment checks in ADR-0056. The four SpiffWorkflow probes with a CEL
   adapter and replay of each prefix pass (ADR-0015). Reject unsupported
   expressions without falling back to Python. Keep the recorded decisions for
   replay.
2. **Establish identity and access.** Identity migrations, local administrator
   bootstrap, sessions, group reconciliation, local login, browser OIDC and
   device login are in place. Mock provider tests cover login, refresh, reuse,
   credential rotation, revocation and membership changes. Live loopback tests
   cover HTTP and WebSocket authentication, including idle socket expiry. The
   CLI exercises the API routes or records an exemption. Finish the loopback
   fallback (US-AUTH-05), administration, scheduled cleanup and a browser test
   of local form submission. Add production WebSocket subscriptions with the
   first live run view.
3. **Deploy one immutable definition.** Begin with US-DES-01–03 and US-DES-08.
   The archive, XML, graph, actor and mail template checks have isolated tests.
   Connect these checks with extension, form, expression and outcome validation
   before passing a checked graph to SpiffWorkflow. Add immutable storage and
   the deployment API and CLI. Test invalid bundles as well as team sign-off. A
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
   Scope browser authoring separately with the interface design (US-DIS-03). The
   administrator audit reader and liveness and readiness checks are in place.
   Restore a backup and replay a completed run. Require every active story, the
   threat tests, API and CLI parity, and 100% statement and branch coverage
   before release.

## Verification

Use `uv sync --locked` in the checkout. Run
`uv run pytest tests/unit tests/contract --no-cov` for the isolated dependency
probes. Run `uv run pytest tests/integration --no-cov` for the database checks.
These focused commands do not replace the full checks.

Run `uv run pre-commit run --all-files`, `uv run pytest --cov-fail-under=100`
and `uv build` at each checkpoint. The story check counts markers, not satisfied
acceptance criteria. Review each story against its assertions. Do not mark an
unrelated test to make the count pass.
