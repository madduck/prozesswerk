"""Start example runs in several states through the public API.

`pwk_db` runs it after the team and the example processes exist. It signs in
as each person and uses only the routes a browser uses. Nothing here writes to
the database.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import uuid4

import httpx2

from prozesswerk.api.server import create_server

# The name that examples/team-signoff deploys (its process name, not its id).
TEAM_SIGNOFF = "Team sign-off"


@dataclass(frozen=True)
class Installation:
    """Call the engine as one signed-in person at a time."""

    http: httpx2.AsyncClient
    password: str

    async def login(self, username: str) -> None:
        """Replace the current session with one for this person."""
        self.http.cookies.clear()
        (
            await self.http.post(
                "auth/local/login",
                json={"username": username, "password": self.password},
            )
        ).raise_for_status()

    async def get(self, path: str) -> dict:
        """Read one resource."""
        return (await self.http.get(path)).raise_for_status().json()

    async def post(self, path: str, body: dict) -> dict:
        """Send one command with a new idempotency key."""
        response = await self.http.post(
            path, json=body, headers={"Idempotency-Key": str(uuid4())}
        )
        return response.raise_for_status().json()

    async def upload(self, path: str, archive: bytes) -> None:
        """Send one ZIP archive with a new idempotency key."""
        (
            await self.http.post(
                path,
                content=archive,
                headers={
                    "Content-Type": "application/zip",
                    "Idempotency-Key": str(uuid4()),
                },
            )
        ).raise_for_status()


@asynccontextmanager
async def installation(password: str) -> AsyncIterator[Installation]:
    """Run the engine in this process. Every account has the same password."""
    app = create_server()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers={"X-Prozesswerk-Request": "1", "X-Prozesswerk-Session": "cookie"},
        ) as http,
    ):
        yield Installation(http, password)


async def populate(password: str) -> bool:
    """Create the scenario runs. Return False, creating nothing, if runs exist."""
    async with installation(password) as api:

        async def submit(run: str, **data: str) -> None:
            (task,) = (await api.get(f"tasks?run={run}"))["items"]
            await api.post(
                f"tasks/{task['id']}/submissions",
                {"head_seq": task["head_seq"], "data": data},
            )

        await api.login("jane")
        if (await api.get("runs"))["items"]:
            return False
        definition = next(
            (
                item
                for item in (await api.get("definitions?startable=true"))["items"]
                if item["name"] == TEAM_SIGNOFF
            ),
            None,
        )
        if definition is None:
            raise LookupError(f"{TEAM_SIGNOFF!r} is not deployed. Run pwk_db examples.")
        # Run 1 waits at draft. Run 2 waits at sign-off. Run 3 is half joined, with
        # Alice still open. Run 4 is completed.
        runs = [
            (await api.post("runs", {"definition_id": definition["id"]}))["id"]
            for _ in range(4)
        ]
        half_joined, completed = runs[2:]
        for run in runs[1:]:
            await submit(run, summary="Q4 budget draft")

        await api.login("mary")
        for run in (half_joined, completed):
            await submit(run)

        await api.login("joe")
        for run in (half_joined, completed):
            await submit(run, result="Joe’s figures", private="Joe’s notes")

        await api.login("alice")
        await submit(completed, result="Alice’s figures", private="Alice’s notes")

        await api.login("emily")
        await submit(completed, deliverable="Q4 budget, signed off")
    return True
