# ADR-0061: Serve FastAPI with Uvicorn

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-15

## Context

FastAPI implements the application, not the listener. The in-process test
transport cannot verify HTTP framing or WebSocket upgrades.

## Decision

Use `uvicorn[standard]` to serve the ASGI factory. Terminate TLS at the trusted
reverse proxy. Disable default access logs because they can include callback
query strings. Do not trust arbitrary forwarded addresses.

## Consequences

The server and its WebSocket support are runtime dependencies. Test the listener
on loopback as well as testing the application in process.

## History

- 2026-12-29: Send Uvicorn's logs through the root logger as plain lines at the
  level of `--log-level`. Development uses Uvicorn directly, not the FastAPI
  CLI, whose banner cannot be turned off.
- 2026-12-19: Report startup settings errors from `app.py` without a traceback
  or input values.
- 2026-12-18: Expose the factory through `app.py` for the FastAPI CLI. Keep
  Uvicorn access logs off for this entry point.
- 2026-12-15: Approved the dependency and verified the HTTP listener with
  PostgreSQL.
