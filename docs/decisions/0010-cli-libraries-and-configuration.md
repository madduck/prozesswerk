# ADR-0010: CLI libraries and configuration

- **Status:** Accepted
- **Specs:** `docs/auth.md`
- **Date:** 2026-12-13

## Context

The CLI needs a command framework, configuration management and an HTTP client.
Standard-library options are weaker, and hand-rolled configuration is
error-prone.

## Decision

Typer for commands. pydantic-settings for configuration, with precedence flags,
environment, TOML file, defaults. httpx2 as the HTTP client. platformdirs for
paths.

## Consequences

httpx2 is maintained by the Pydantic team and requires Python 3.11.
`tests/contract/test_transport.py` confirms that a Typer command can use
`httpx2.AsyncClient` with `ASGITransport` to call FastAPI in the same process.
The probe checks argument parsing, the HTTP response and command output. It does
not cover application startup or shutdown.

## History

- 2026-12-13: Accepted.
- 2026-12-14: Confirmed the test transport with httpx2 2.18.1.
