"""Exercise administrator commands against the application over HTTP."""

import asyncio
import json
from pathlib import Path
from uuid import UUID, uuid4

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select
from typer.testing import CliRunner

from prozesswerk.api.problems import problem_type
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.cli import app, client
from prozesswerk.db.identity import GroupMembership, Source
from prozesswerk.db.runs import CommandReceipt
from prozesswerk.processes import cursors

from .test_api import CREDS, HEADERS, NOW, _transport

ADMIN_ROUTES = {
    ("get", "/api/v1/users"),
    ("post", "/api/v1/users"),
    ("get", "/api/v1/groups"),
    ("post", "/api/v1/groups"),
    ("delete", "/api/v1/groups/{group}"),
    ("put", "/api/v1/users/{user_id}/local-groups/{group}"),
    ("delete", "/api/v1/users/{user_id}/local-groups/{group}"),
    ("post", "/api/v1/users/{user_id}/deactivate"),
    ("post", "/api/v1/users/{user_id}/reactivate"),
    ("post", "/api/v1/users/{user_id}/display-name"),
    ("post", "/api/v1/users/{user_id}/password"),
}


@pytest.mark.story("US-OPS-01")
def test_administration_commands(
    app_database: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with Session(app_database) as db, db.begin():
        bootstrap(db, "jane", CREDS["password"], at=NOW)
    transport = _transport(app_database)
    factory = httpx2.AsyncClient
    keys: dict[str, str] = {}
    calls: set[tuple[str, str]] = set()
    name = "Review #1?"
    user_id = "pending"

    async def record(request: httpx2.Request) -> None:
        path = request.url.path
        if not path.startswith("/api/v1/auth/"):
            assert request.headers["X-Prozesswerk-Request"] == "1"
            assert request.headers["Authorization"].startswith("Bearer ")
            path = path.replace(user_id, "{user_id}").replace(name, "{group}")
            if request.method == "POST":
                keys.setdefault(path, request.headers["Idempotency-Key"])
            calls.add((request.method.lower(), path))

    monkeypatch.setattr(
        client,
        "AsyncClient",
        lambda **kwargs: factory(
            transport=transport, event_hooks={"request": [record]}, **kwargs
        ),
    )
    monkeypatch.setattr(client, "user_state_path", lambda _: tmp_path / "state")
    monkeypatch.setattr(client, "user_config_path", lambda _: tmp_path)
    monkeypatch.setenv("PROZESSWERK_SERVER", "https://example.org")
    runner = CliRunner()
    password = "new-local-password"

    def command(*args: str, stdin: str = "", code: int = 0) -> str:
        result = runner.invoke(app, list(args), input=stdin, catch_exceptions=False)
        assert password not in result.output and CREDS["password"] not in result.output
        assert result.exit_code == code, result.output
        return result.stdout

    command("auth", "login", "--local", "jane", stdin=CREDS["password"] + "\n")
    command("groups", "create", "..", code=2)
    command("users", "create", "x" * 256, stdin=(password + "\n") * 2, code=2)
    user = json.loads(command("users", "create", "joe", stdin=(password + "\n") * 2))
    user_id = user["id"]
    assert user == {
        "id": user_id,
        "display_name": "joe",
        "is_active": True,
        "groups": [],
    }
    group = json.loads(command("groups", "create", name))
    assert group["name"] == name
    assert (
        json.loads(
            command(
                "users",
                "create",
                "joe",
                "--idempotency-key",
                keys["/api/v1/users"],
                stdin=(password + "\n") * 2,
            )
        )
        == user
    )
    assert (
        json.loads(
            command(
                "groups", "create", name, "--idempotency-key", keys["/api/v1/groups"]
            )
        )
        == group
    )
    assert group in json.loads(command("groups", "list"))["items"]
    first = json.loads(command("users", "list", "--limit", "1"))
    second = json.loads(command("users", "list", "--cursor", first["next_cursor"]))
    assert second["next_cursor"] is None
    assert {**user, "local_login": True} in first["items"] + second["items"]
    for verb in ("add", "remove"):
        for changed in (True, False):
            assert json.loads(command("groups", verb, user_id, name)) == {
                "changed": changed
            }
    assert json.loads(command("groups", "delete", name)) == {"changed": True}
    command("users", "set-password", user_id, stdin="short\nshort\n", code=1)
    long = "x" * 4097 + "\n"
    command("users", "set-password", user_id, stdin=long + long, code=2)
    command("users", "set-password", user_id, stdin=(password + "\n") * 2)
    command("auth", "login", "--local", "joe", stdin=password + "\n")
    assert name not in json.loads(command("auth", "whoami"))["groups"]
    command("users", "list", code=1)
    command(
        "users",
        "set-password",
        user_id,
        "--current",
        stdin=f"{password}\n{password}\n{password}\n",
    )
    command("auth", "login", "--local", "jane", stdin=CREDS["password"] + "\n")
    deactivate = ("users", "deactivate", user_id, "--reason", "left the team")
    assert json.loads(command(*deactivate)) == {"changed": True}
    assert json.loads(command(*deactivate)) == {"changed": False}
    assert command("users", "reactivate", user_id) == ""
    command("users", "reactivate", user_id, "--idempotency-key", str(uuid4()))
    command("users", "set-display-name", user_id, "   ", code=2)
    assert command("users", "set-display-name", user_id, "Joe Bloggs") == ""
    assert calls == ADMIN_ROUTES


def test_administration_errors(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        uid = bootstrap(db, "jane", CREDS["password"], at=NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            base_url="https://example.org/api/v1/",
            transport=_transport(app_database),
            headers=HEADERS,
        ) as http:
            assert (await http.get("groups")).status_code == 401
            login = await http.post("auth/local/login", json=CREDS)
            http.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            for route, payload in (("users", CREDS), ("groups", {"name": "Review"})):
                for headers in ({}, {"Idempotency-Key": "invalid"}):
                    assert (
                        await http.post(route, json=payload, headers=headers)
                    ).status_code == 422
            http.headers["Idempotency-Key"] = str(uuid4())
            for body, status in (
                (CREDS, 409),
                ({**CREDS, "username": "bad\x00name"}, 422),
            ):
                response = await http.post("users", json=body)
                assert response.status_code == status
                if status == 409:
                    assert response.json()["type"] == problem_type("username_taken")
                assert CREDS["password"] not in response.text
            # A well-formed cursor past the end is an empty page, not 422 (ADR-0100).
            past = cursors.encode_key(("Zulu", uuid4()))
            page = await http.get("groups", params={"cursor": past})
            assert page.json() == {"items": [], "next_cursor": None}
            # A cursor from before ADR-0100 is a UUID, which is malformed now.
            # PostgreSQL cannot compare text with a NUL, so that is malformed too.
            for bad in (str(uuid4()), cursors.encode_key(("a\x00", uuid4()))):
                bad_page = await http.get("groups", params={"cursor": bad})
                assert bad_page.status_code == 422
            path = f"users/{uid}/local-groups/"
            assert (await http.put(path + "missing")).status_code == 404
            last = await http.delete(path + "Administrators")
            assert last.status_code == 409
            assert last.json()["type"] == problem_type("last_active_administrator")
            local = {**CREDS, "username": "joe"}
            assert (await http.post("users", json=local)).status_code == 201
            login = await http.post("auth/local/login", json=local)
            http.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            for method, route in ADMIN_ROUTES:
                url = route.removeprefix("/api/v1/").format(
                    user_id=uid, group="Administrators"
                )
                body = local if route.endswith("users") else {"name": "Review"}
                if route.endswith("deactivate"):
                    body = {"reason": "left the team"}
                if route.endswith("password"):
                    body = {"password": "a-long-enough-password"}
                if route.endswith("display-name"):
                    body = {"display_name": "Joe Bloggs"}
                response = await http.request(
                    method, url, json=body if method == "post" else None
                )
                assert response.status_code == 403

    asyncio.run(exercise())


def test_list_cursors_outlive_their_rows(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        bootstrap(db, "jane", CREDS["password"], at=NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            base_url="https://example.org/api/v1/",
            transport=_transport(app_database),
            headers=HEADERS,
        ) as http:
            login = await http.post("auth/local/login", json=CREDS)
            http.headers["Authorization"] = "Bearer " + login.json()["access_token"]

            async def post(route: str, body: dict[str, str]) -> httpx2.Response:
                key = {"Idempotency-Key": str(uuid4())}
                return await http.post(route, json=body, headers=key)

            for name in ("Alpha", "Bravo", "Charlie"):
                assert (await post("groups", {"name": name})).status_code == 201
            first = (await http.get("groups?limit=2")).json()
            assert [g["name"] for g in first["items"]] == ["Administrators", "Alpha"]
            # The row the cursor names leaves the list between two pages (ADR-0022).
            assert (await http.delete("groups/Alpha")).status_code == 200
            second = await http.get(
                "groups", params={"limit": 2, "cursor": first["next_cursor"]}
            )
            assert second.status_code == 200
            assert [g["name"] for g in second.json()["items"]] == ["Bravo", "Charlie"]
            assert second.json()["next_cursor"] is None

            ids = {}
            for name in ("ann", "bob", "cy"):
                created = await post(
                    "users", {"username": name, "password": CREDS["password"]}
                )
                assert created.status_code == 201
                ids[name] = created.json()["id"]
            first = (await http.get("users?limit=2")).json()
            assert [u["display_name"] for u in first["items"]] == ["ann", "bob"]
            # Renaming the cursor row moves it. The next page starts after its old name.
            renamed = await post(
                f"users/{ids['bob']}/display-name", {"display_name": "zed"}
            )
            assert renamed.status_code == 204
            names: list[str] = []
            cursor = first["next_cursor"]
            while cursor is not None:
                page = await http.get("users", params={"limit": 2, "cursor": cursor})
                assert page.status_code == 200
                names += [u["display_name"] for u in page.json()["items"]]
                cursor = page.json()["next_cursor"]
            assert names[0] == "cy" and names[-1] == "zed" and "bob" not in names

            assert (await http.get("users?cursor=not-a-cursor")).status_code == 422
            assert (await http.get(f"users?cursor={uuid4()}")).status_code == 422

    asyncio.run(exercise())


def test_administration_replay(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        uid = bootstrap(db, "jane", CREDS["password"], at=NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            base_url="https://example.org/api/v1/",
            transport=_transport(app_database),
            headers=HEADERS,
        ) as http:
            login = await http.post("auth/local/login", json=CREDS)
            http.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            http.headers["Idempotency-Key"] = str(uuid4())
            local = {**CREDS, "username": "joe"}
            group = {"name": "Review"}
            user = await http.post("users", json=local)
            assert user.status_code == 201
            assert (await http.post("groups", json=group)).status_code == 201
            for route, changed in (
                ("users", {**local, "password": "different-passphrase"}),
                ("users", {**local, "username": "mary"}),
                ("groups", {"name": "Other"}),
            ):
                conflict = await http.post(route, json=changed)
                assert conflict.status_code == 409
                assert conflict.json()["type"] == problem_type("idempotency_conflict")
            with Session(app_database) as db, db.begin():
                for receipt in db.exec(
                    select(CommandReceipt).where(CommandReceipt.actor_id == uid)
                ):
                    receipt.expires_at = NOW
            local["username"] = "mary"
            group["name"] = "Other"
            assert (await http.post("users", json=local)).status_code == 201
            assert (await http.post("groups", json=group)).status_code == 201
            assert (
                await http.put(f"users/{user.json()['id']}/local-groups/Administrators")
            ).status_code == 200
            assert (
                await http.delete(f"users/{uid}/local-groups/Administrators")
            ).status_code == 200
            assert (await http.post("users", json=local)).status_code == 403
            assert (await http.post("groups", json=group)).status_code == 403

    asyncio.run(exercise())


def test_membership_views(app_database: Engine) -> None:
    with Session(app_database) as db, db.begin():
        bootstrap(db, "jane", CREDS["password"], at=NOW)

    async def exercise() -> None:
        async with httpx2.AsyncClient(
            base_url="https://example.org/api/v1/",
            transport=_transport(app_database),
            headers=HEADERS,
        ) as http:
            login = await http.post("auth/local/login", json=CREDS)
            http.headers["Authorization"] = "Bearer " + login.json()["access_token"]
            http.headers["Idempotency-Key"] = str(uuid4())
            joe = (await http.post("users", json={**CREDS, "username": "joe"})).json()
            finance = (await http.post("groups", json={"name": "Finance"})).json()
            assert joe["groups"] == [] and finance["members"] == []
            path = f"users/{joe['id']}/local-groups/Finance"
            assert (await http.put(path)).json() == {"changed": True}
            with Session(app_database) as db, db.begin():
                db.add(
                    GroupMembership(
                        user_id=UUID(joe["id"]),
                        group_id=UUID(finance["id"]),
                        source=Source.oidc,
                    )
                )
            page = (await http.get("users")).json()["items"]
            joe_view = next(item for item in page if item["id"] == joe["id"])
            assert sorted(joe_view["groups"], key=lambda g: g["source"]) == [
                {"group_id": finance["id"], "name": "Finance", "source": "local"},
                {"group_id": finance["id"], "name": "Finance", "source": "oidc"},
            ]
            members = (await http.get("groups")).json()["items"]
            finance_view = next(item for item in members if item["id"] == finance["id"])
            assert {m["source"] for m in finance_view["members"]} == {"local", "oidc"}
            assert all(m["user_id"] == joe["id"] for m in finance_view["members"])
            assert (await http.delete(path)).json() == {"changed": True}
            members = (await http.get("groups")).json()["items"]
            finance_view = next(item for item in members if item["id"] == finance["id"])
            assert [m["source"] for m in finance_view["members"]] == ["oidc"]

    asyncio.run(exercise())
