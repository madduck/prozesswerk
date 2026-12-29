# ADR-0120: Run the engine in containers

- **Status:** Accepted
- **Specs:** `docs/operations.md`
- **Date:** 2026-12-25

## Context

The Compose file ran PostgreSQL only (ADR-0105). A deployment still had to
create the roles, migrate and start the API by hand. We also want one stack that
serves an interface and the engine on one port, but the engine knows no
interface (ADR-0047).

## Decision

This repository owns a `deploy/Containerfile` for the engine and one Compose
file, `deploy/compose.yaml`. It runs PostgreSQL, the roles, a one-shot migration
and the API. It builds only the engine image and pulls the PostgreSQL image. It
publishes no port and names no interface. The interface's repository has its own
Compose file, which repeats these services with the published engine image
(ADR-0133) and adds the interface and the reverse proxy. This repository's file
builds the image from the checkout.

All settings come from a `.env` file beside the Compose file. Compose reads it
from there, so no file path is set anywhere. The engine's Compose file passes
each setting it supports to the API by name, and leaves out those not set. A
shell variable with the same name overrides `.env`, so the operator unsets those
first.

The PostgreSQL container is the default. Setting `PROZESSWERK_DB_HOST` points
the engine at another server, and the container starts only with
`COMPOSE_PROFILES=database`, which `env.example` sets. The operator then creates
the roles there.

The API trusts `X-Forwarded-For` from every peer, because only containers on its
network can reach it. The proxy must replace the header with one address.

## Consequences

One command starts a complete installation, without a checkout of the engine,
and an operator has one file to protect. A change to the services here must be
copied to each interface's file by hand. Role passwords go into URLs and SQL, so
they must be letters and digits. The shell can override `.env`, which a separate
settings file avoided. PostgreSQL creates the roles only on an empty volume. An
existing database needs them created by hand.

Publishing the API port directly would let clients choose their own address and
avoid the login limit for each address.

## History

- 2026-12-25: Accepted.
- 2026-12-25: Added `PWK_DB_HOST` for a server outside the stack.
- 2026-12-25: The image uses Python 3.14, the version that development uses.
- 2026-12-25: Settings move from a separate environment file into `.env` beside
  the Compose files. The superuser password becomes `PWK_DB_PASSWORD`.
- 2026-12-28: The Compose files and `Containerfile` moved to `deploy/`. The
  build context stays the repository root, so `.dockerignore` stays there too.
- 2026-12-28: `compose.engine.yaml` is merged into `compose.yaml`, so one file
  runs the engine and its database.
- 2026-12-28: Werkbank no longer includes the engine's Compose file. It repeats
  the services and pulls the published image.
- 2026-12-28: The password variables are `PROZESSWERK_DB_*_PASSWORD` (ADR-0136).
- 2026-12-29: The other `PWK_DB_*` variables become `PROZESSWERK_DB_*` too.
- 2026-12-29: The Compose profile `database` replaces
  `PROZESSWERK_DB_CONTAINERS`. The port has its own variable, and Compose passes
  every engine setting.
