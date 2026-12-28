"""Seed and populate the development database.

Start and stop the database with Compose, from the repository root:

    podman compose -f deploy/compose.dev.yaml up -d
    podman compose -f deploy/compose.dev.yaml down

Then run, with the database up:

    uv run --locked python -m scripts.db ACTION

Actions:

- seed: bootstrap the administrator, create the example team through the API,
  and create the scenario runs. Run it once on an empty database.
- scenarios: create the scenario runs in an installation with a team. It does
  nothing if runs already exist.

Passwords come from the environment, with the fallbacks in
deploy/compose.dev.yaml. The seeded accounts use PROZESSWERK_DB_SEED_PASSWORD. A password
that is not set falls back to changeme, with a warning.

This script never starts the API server. Start it with the settings in
deploy/dev-server.env, from the repository root:

    set -a; . ./deploy/dev-server.env; set +a
    uv run --locked fastapi dev --port 8002
"""

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import httpx2
from sqlmodel import Session

from prozesswerk.api.server import create_server
from prozesswerk.auth.bootstrap import AdministratorExists, bootstrap
from prozesswerk.db.engine import database_engine
from scripts.scenarios import populate

DB_NAME = "prozesswerk_dev"


async def seed(password: str) -> None:
    """Bootstrap an empty installation and use the real API for all other writes."""
    engine = database_engine()
    try:
        with Session(engine) as db, db.begin():
            bootstrap(db, "admin", password, at=datetime.now(UTC))
    finally:
        engine.dispose()

    app = create_server()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers={"X-Prozesswerk-Request": "1", "X-Prozesswerk-Session": "cookie"},
        ) as http,
    ):

        async def create(path: str, **fields: str) -> str:
            response = await http.post(
                path, json=fields, headers={"Idempotency-Key": str(uuid4())}
            )
            return response.raise_for_status().json()["id"]

        async def login(username: str) -> None:
            http.cookies.clear()
            (
                await http.post(
                    "auth/local/login",
                    json={"username": username, "password": password},
                )
            ).raise_for_status()

        await login("admin")
        users = {
            name: await create("users", username=name, password=password)
            for name in ("jane", "mary", "ben", "joe", "alice", "emily", "auditor")
        }
        for group, members in {
            "Designers": ["jane"],
            "Finance": ["mary", "ben"],
            "Auditors": ["auditor"],
        }.items():
            await create("groups", name=group)
            for member in members:
                (
                    await http.put(f"users/{users[member]}/local-groups/{group}")
                ).raise_for_status()
        await login("jane")
        root = Path("examples/team-signoff/bundle")
        archive = BytesIO()
        with ZipFile(archive, "w") as bundle:
            for path in root.rglob("*"):
                if path.is_file():
                    bundle.write(path, path.relative_to(root))
        (
            await http.post(
                "definitions",
                content=archive.getvalue(),
                headers={
                    "Content-Type": "application/zip",
                    "Idempotency-Key": str(uuid4()),
                },
            )
        ).raise_for_status()


def _password(variables: list[str]) -> str:
    """Return the first set variable's value, or changeme. Warn if the first is unset."""
    if not os.environ.get(variables[0]):
        print(f"WARNING: {variables[0]} is not set. Using a fallback.", file=sys.stderr)
    for name in variables:
        if os.environ.get(name):
            return os.environ[name]
    return "changeme"


def _environment() -> dict[str, str]:
    """Return the engine settings for this process, as deploy/dev-server.env does."""
    runtime = _password(
        [
            "PROZESSWERK_DB_RUNTIME_PASSWORD",
            "PROZESSWERK_DB_READER_PASSWORD",
            "PROZESSWERK_DB_ADMIN_PASSWORD",
        ]
    )
    reader = _password(
        [
            "PROZESSWERK_DB_READER_PASSWORD",
            "PROZESSWERK_DB_RUNTIME_PASSWORD",
            "PROZESSWERK_DB_ADMIN_PASSWORD",
        ]
    )
    return {
        "PROZESSWERK_DATABASE_URL": f"postgresql+psycopg://runtime:{runtime}@127.0.0.1:15433/{DB_NAME}",
        "PROZESSWERK_DATA_DATABASE_URL": f"postgresql+psycopg://reader:{reader}@127.0.0.1:15433/{DB_NAME}",
        "PROZESSWERK_SESSION__SIGNING_KEY": os.environ.get(
            "PWK_SIGNING_KEY", "changeme-dev-only-signing-key-0000000000"
        ),
        "PROZESSWERK_SESSION__SESSION_TTL": "P1D",
        "PROZESSWERK_AUTH__LOCAL_ENABLED": "true",
        "PROZESSWERK_AUTH__LIMITS": '{"per_username":5,"per_ip":30,"window":"PT5M"}',
    }


def _seed(password: str) -> None:
    try:
        asyncio.run(seed(password))
    except AdministratorExists:
        raise SystemExit(
            "An administrator already exists. Seed only an empty database. "
            "To start over, run podman compose down -v, then up -d, then seed."
        ) from None
    _scenarios(password)


def _scenarios(password: str) -> None:
    created = asyncio.run(populate(password))
    print("Scenario runs created." if created else "Scenario runs already exist.")


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["seed", "scenarios"])
    action = parser.parse_args().action
    # Read the passwords before the loop below removes them.
    password = _password(["PROZESSWERK_DB_SEED_PASSWORD"])
    environment = _environment()
    for name in list(os.environ):
        if name.startswith("PROZESSWERK_"):
            del os.environ[name]
    os.environ.update(environment)
    match action:
        case "seed":
            _seed(password)
        case "scenarios":
            _scenarios(password)


if __name__ == "__main__":
    _main()
