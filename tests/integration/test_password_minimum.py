"""One configured password minimum for creation, holder change and administrator set."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx2
import pytest
from sqlalchemy import Engine
from sqlmodel import Session

from prozesswerk.auth.administration import create_local_user
from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.config.auth import AuthConfig, LoginLimits

from .test_password import ADMIN, OLD, _change, _client, _login

NOW = datetime(2026, 12, 20, 9, tzinfo=UTC)
LIMITS = LoginLimits(per_username=2, per_ip=50, window=timedelta(minutes=5))
PREVIOUS = "twelve-chars"


def _config(minimum: int) -> AuthConfig:
    return AuthConfig(local_enabled=True, limits=LIMITS, password_min_length=minimum)


async def _create(
    http: httpx2.AsyncClient, actor: dict, username: str, password: str
) -> httpx2.Response:
    return await http.post(
        "users",
        json={"username": username, "password": password},
        headers={
            "Authorization": f"Bearer {actor['access_token']}",
            "Idempotency-Key": str(uuid4()),
        },
    )


@pytest.mark.story("US-AUTH-07")
@pytest.mark.parametrize("minimum", [12, 16])
def test_one_minimum_applies_to_creation_change_and_set(
    app_database: Engine, minimum: int
) -> None:
    with Session(app_database) as db, db.begin():
        sam = bootstrap(db, "sam", ADMIN, at=NOW)
        joe = create_local_user(db, sam, "joe", OLD, at=NOW).id
    short = "x" * (minimum - 1)
    exact = "y" * minimum

    async def exercise() -> None:
        async with _client(app_database, _config(minimum)) as http:
            admin = await _login(http, "sam", ADMIN)
            holder = await _login(http, "joe", OLD)
            created = await _create(http, admin, "ann", short)
            assert created.status_code == 422
            assert short not in created.text
            assert (await _create(http, admin, "ann", exact)).status_code == 201
            changed = await _change(http, holder, joe, short, current=OLD)
            assert changed.status_code == 422
            assert short not in changed.text
            holder_change = await _change(http, holder, joe, exact, current=OLD)
            assert holder_change.status_code == 204, holder_change.text
            set_short = await _change(http, admin, joe, short)
            assert set_short.status_code == 422
            assert short not in set_short.text
            assert (await _change(http, admin, joe, exact)).status_code == 204

    asyncio.run(exercise())


@pytest.mark.story("US-AUTH-07")
def test_password_set_under_older_minimum_still_logs_in(
    app_database: Engine,
) -> None:
    with Session(app_database) as db, db.begin():
        sam = bootstrap(db, "sam", ADMIN, at=NOW)
        create_local_user(db, sam, "joe", PREVIOUS, at=NOW)

    async def exercise() -> None:
        async with _client(app_database, _config(16)) as http:
            await _login(http, "joe", PREVIOUS)

    asyncio.run(exercise())
