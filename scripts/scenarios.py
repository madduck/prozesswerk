"""Start example runs in several states through the public API.

`scripts.db seed` runs it after the team exists. It signs in as each person and
uses only the routes a browser uses. Nothing here writes to the database.
"""

from uuid import uuid4

import httpx2

from prozesswerk.api.server import create_server

HEADERS = {"X-Prozesswerk-Request": "1", "X-Prozesswerk-Session": "cookie"}


async def populate(password: str) -> bool:
    """Create the scenario runs. Return False, creating nothing, if runs exist."""
    app = create_server()
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="https://example.org/api/v1/",
            headers=HEADERS,
        ) as http,
    ):

        async def login(username: str) -> None:
            http.cookies.clear()
            (
                await http.post(
                    "auth/local/login",
                    json={"username": username, "password": password},
                )
            ).raise_for_status()

        async def get(path: str) -> dict:
            return (await http.get(path)).raise_for_status().json()

        async def post(path: str, body: dict) -> dict:
            response = await http.post(
                path, json=body, headers={"Idempotency-Key": str(uuid4())}
            )
            return response.raise_for_status().json()

        async def submit(run: str, **data: str) -> None:
            (task,) = (await get(f"tasks?run={run}"))["items"]
            await post(
                f"tasks/{task['id']}/submissions",
                {"head_seq": task["head_seq"], "data": data},
            )

        await login("jane")
        if (await get("runs"))["items"]:
            return False
        definition = (await get("definitions?startable=true"))["items"][0]
        # Run 1 waits at draft. Run 2 waits at sign-off. Run 3 is half joined, with
        # Alice still open. Run 4 is completed.
        runs = [
            (await post("runs", {"definition_id": definition["id"]}))["id"]
            for _ in range(4)
        ]
        half_joined, completed = runs[2:]
        for run in runs[1:]:
            await submit(run, summary="Q4 budget draft")

        await login("mary")
        for run in (half_joined, completed):
            await submit(run)

        await login("joe")
        for run in (half_joined, completed):
            await submit(run, result="Joe’s figures", private="Joe’s notes")

        await login("alice")
        await submit(completed, result="Alice’s figures", private="Alice’s notes")

        await login("emily")
        await submit(completed, deliverable="Q4 budget, signed off")
    return True
