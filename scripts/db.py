"""Fill a development database with accounts, example processes and runs.

Start the database, set the environment and migrate first (see env.example).
Then run from the repository root:

    uv run --locked pwk_db ACTION

Actions:

- users: create the administrator, the example accounts and their groups. It
  needs an installation without an administrator.
- examples: deploy every process in examples/. Another call deploys only those
  that changed, as new versions.
- scenarios: start team sign-off runs in several states. It does nothing if Jane
  already sees a run.
- seed: all of the above, in this order.

Every account has the password in PROZESSWERK_DB_SEED_PASSWORD. The script works
only on a server on this machine, because that password is not a secret.
"""

import argparse
import asyncio
import os
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from sqlmodel import Session

from prozesswerk.auth.bootstrap import AdministratorExists, bootstrap
from prozesswerk.db.engine import database_engine
from scripts.migrate import login_url
from scripts.scenarios import installation, populate

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
ACCOUNTS = ("jane", "mary", "ben", "joe", "alice", "emily", "auditor")
# Every group that a process in examples/ names, and the group of the auditor.
GROUPS = {
    "Designers": ["jane"],
    "Finance": ["mary", "ben"],
    "Auditors": ["auditor"],
    "Technical Board": ["jane", "joe", "alice"],
    "Committee": ["jane", "mary", "ben", "joe", "alice"],
    "Chairs": ["emily"],
    "Staff": ["jane", "joe", "alice"],
    "Management": ["emily"],
    "Panel": ["jane", "mary", "joe"],
}


async def users(password: str) -> None:
    """Bootstrap an empty installation and create the rest through the real API."""
    engine = database_engine()
    try:
        with Session(engine) as db, db.begin():
            bootstrap(db, "admin", password, at=datetime.now(UTC))
    finally:
        engine.dispose()

    async with installation(password) as api:
        await api.login("admin")
        ids = {
            name: (await api.post("users", {"username": name, "password": password}))[
                "id"
            ]
            for name in ACCOUNTS
        }
        for group, members in GROUPS.items():
            await api.post("groups", {"name": group})
            for member in members:
                (
                    await api.http.put(f"users/{ids[member]}/local-groups/{group}")
                ).raise_for_status()


async def examples(password: str) -> None:
    """Deploy every example as the designer Jane."""
    async with installation(password) as api:
        await api.login("jane")
        for root in sorted(EXAMPLES.glob("*/bundle")):
            archive = BytesIO()
            with ZipFile(archive, "w") as bundle:
                for path in root.rglob("*"):
                    if path.is_file():
                        bundle.write(path, path.relative_to(root))
            await api.upload("definitions", archive.getvalue())


async def seed(password: str, action: str = "seed") -> None:
    """Run one action, or all of them in order."""
    if action in ("users", "seed"):
        await users(password)
        print(f"Created admin, {', '.join(ACCOUNTS)}.")
    if action in ("examples", "seed"):
        await examples(password)
        print("Deployed the example processes.")
    if action in ("scenarios", "seed"):
        created = await populate(password)
        print("Scenario runs created." if created else "Scenario runs already exist.")


def main() -> None:
    """Run the action named on the command line."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("action", choices=["seed", "users", "examples", "scenarios"])
    action = parser.parse_args().action
    if not os.environ.get("PROZESSWERK_DB_SEED_PASSWORD"):
        raise SystemExit("PROZESSWERK_DB_SEED_PASSWORD is not set. See env.example.")
    url = login_url("runtime", "PROZESSWERK_DB_RUNTIME_PASSWORD")
    if url.host not in ("127.0.0.1", "::1", "localhost"):
        raise SystemExit("Refusing to seed a database on another machine.")
    try:
        asyncio.run(seed(os.environ["PROZESSWERK_DB_SEED_PASSWORD"], action))
    except AdministratorExists:
        raise SystemExit(
            "An administrator already exists. Create the accounts only in an empty "
            "database. To start over, see docs/repository-setup.md."
        ) from None


if __name__ == "__main__":
    main()
