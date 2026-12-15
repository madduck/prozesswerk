# ADR-0056: CEL library

- **Status:** Dependency approved, technical evaluation in progress
- **Specs:** `docs/processes.md`, `docs/testing.md`
- **Date:** 2026-12-15

## Context

Conditions, quorum expressions and deploy-time checks are written in CEL
(ADR-0016). The engine's routing and quorum must behave the way the expression
reads, so the implementation should follow the language's reference semantics.
The library is a runtime dependency and needs approval (AGENTS.md).

Two Python options exist on PyPI:

- **cel-expr-python** (cel-expr organisation, 0.1.4). A Python wrapper around
  the CEL C++ reference implementation. It supports declared variable types in
  the environment, which the deploy-time checks need. It ships compiled code, so
  installation depends on wheels for our platforms.
- **cel-python** (cloud-custodian, 0.5.0, ten releases). A pure-Python
  implementation of CEL. It installs anywhere and is simple to read, but it is a
  separate implementation, so its behaviour at the edges may differ from the
  reference.

## Decision

Evaluate the approved **cel-expr-python** dependency. Routing and quorum are the
core of the engine's behaviour, and they should follow the reference semantics
rather than a re-implementation. The cost is compiled code and a younger
package.

Before acceptance, a spike must confirm:

1. Wheels exist for the platforms we run on, including the container base image.
2. The custom helpers (`one`, `majority`, `all`, `count(n)`, `percent(p)`,
   `min(a, b)`) can be declared as functions in the environment.
3. Deploy-time type checking rejects an undeclared variable.
4. Evaluation can be bounded. The library may not bound cost itself, so
   expression depth is checked on the parsed tree at deploy (threat T-16).

If the spike fails on (1) or (2), fall back to cel-python and record the reason
here.

## Spike result

Version 0.1.4 installs on this Linux x86-64 host with CPython 3.14. PyPI lists
manylinux wheels for CPython 3.11 to 3.14 on x86-64 and arm64. Verify the actual
container image before release.

`tests/unit/test_cel.py` verifies all six helper declarations, bare integer
names, the `all` list macro, compile-time rejection of unknown names and invalid
argument types, and routing through two SpiffWorkflow graphs.

In 0.1.4, `items.all(x, x >= 0)` succeeds on 9,999 positive integers but raises
`Iteration budget exceeded` on 10,000. Repeating the evaluation fails again. The
same compiled expression still works on a smaller list. This limit counts
iterations. It does not bound all CPU or memory use.

## Version 1 limits

Keep the native iteration limit. Report exhaustion as an evaluation error. Do
not retry unchanged inputs or try to resume inside an expression. The binding
serialises expressions, not suspended evaluations. Retain the separate
deployment depth check in T-16.

Allow the engine to yield between committed automatic transitions. Defer a
replenishing allowance per run until measurements show a fairness problem.

## Consequences

One expression language, with reference semantics. Native code joins the
dependency list, which the operations and supply-chain controls (T-31) must
cover.

## History

- 2026-12-15: Proposed. Options compared. Spike to confirm before acceptance.
- 2026-12-15: Martin approved `cel-expr-python` as a runtime dependency.
- 2026-12-15: Accepted the native iteration limit for v1. Deferred per-run
  budgets.
