# ADR-0120: Run the engine in containers

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-25

## Context

`compose.yaml` runs PostgreSQL only (ADR-0105). A deployment still had to create
the roles, migrate and start the API by hand. We also want one stack that serves
an interface and the engine on one port, but the engine knows no interface
(ADR-0047).

## Decision

This repository owns a `Containerfile` for the engine and `compose.engine.yaml`,
which adds the roles, a one-shot migration and the API to `compose.yaml`. It
publishes no port and names no interface. The interface's repository includes
both files and adds the reverse proxy. Images are built from the checkouts.

The engine's own settings come from an environment file, named by
`PWK_ENGINE_ENV_FILE`. Compose lets variables in the operator's shell override
its `.env` file, so a shell with development settings could put them into a
deployment. It does not override values in an environment file.

The PostgreSQL container is the default. Setting `PWK_DB_HOST` points the engine
at another server, and `PWK_DB_CONTAINERS=0` leaves the container out. The
operator then creates the roles there.

The API trusts `X-Forwarded-For` from every peer, because only containers on its
network can reach it. The proxy must replace the header with one address.

## Consequences

One command starts a complete installation, and a second interface can reuse the
engine's files. The three role passwords reach containers as environment values
and as SQL, so they must be letters and digits. PostgreSQL creates the roles
only on an empty volume. An existing database needs them created by hand.

Publishing the API port directly would let clients choose their own address and
avoid the login limit for each address.

## History

- 2026-12-25: Accepted.
- 2026-12-25: Added `PWK_DB_HOST` for a server outside the stack.
- 2026-12-25: The image uses Python 3.14, the version that development uses.
