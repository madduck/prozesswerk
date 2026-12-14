# ADR-0057: Golden runs as Python tests with inline snapshots

- **Status:** Accepted
- **Specs:** `docs/testing.md`
- **Date:** 2026-12-15

## Context

Golden runs were spread across a YAML script, a JSONL event log and a JSON projection, with
a loader joining them. Reviewers had to read three files to follow one scenario, and a
failure showed a raw diff of JSON.

## Decision

Each golden run is a Python test. The scenario is written as method calls, each with its
time. The expected trace is a list of event dicts, and the expected state is a dict, both
written inline. The process bundle stays under `examples/`, where designers own it. Expected
values are managed with `inline-snapshot` (approved, dev group): a deliberate change is
reviewed with `--inline-snapshot=review` and accepted with `--inline-snapshot=fix`.

## Consequences

A scenario and its expected result sit in one file. A failure shows the changed field. The
dependency on `inline-snapshot` is dev-only and does not reach the engine. PyYAML is no
longer needed for the tests and is removed from the setup.

## History

- 2026-12-15: Accepted. Supersedes the YAML, JSONL and JSON golden files.
