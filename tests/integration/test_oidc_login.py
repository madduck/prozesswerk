"""Atomic login for verified provider identities."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.credentials import open_credential
from prozesswerk.auth.groups import effective_groups
from prozesswerk.auth.sessions import issue_oidc
from prozesswerk.auth.tokens import verify_access
from prozesswerk.config.oidc import OIDCConfig
from prozesswerk.db.identity import Identity, User
from prozesswerk.db.sessions import LoginSession, ProviderCredential

from .test_api import NOW, SESSIONS
from .test_provider_credentials import KEYS

CLAIMS = {
    "iss": "https://example.org",
    "sub": "42",
    "email": "jane@example.org",
    "name": "Jane",
    "groups": ["Administrators"],
}


def _login(db: Session, **changes: object) -> UUID:
    pair = issue_oidc(
        db,
        SESSIONS,
        OIDCConfig(),
        KEYS,
        {**CLAIMS, **changes},
        "provider-secret",
        at=NOW,
    )
    access = verify_access(SESSIONS, pair.access_token, at=NOW)
    assert access is not None
    row = db.get(LoginSession, access.session_id)
    assert row.user_id == access.user_id
    assert row.provider == "oidc:" + changes.get("iss", CLAIMS["iss"])
    assert (
        open_credential(KEYS, row, db.get(ProviderCredential, row.id))
        == "provider-secret"
    )
    assert pair.refresh_token != "provider-secret"
    return row.user_id


@pytest.mark.parametrize("field", ["name", "email", "sub"])
def test_invalid_profile_text(session: Session, field: str) -> None:
    with pytest.raises(ValueError):
        _login(session, **{field: "bad\x00text"})
    assert session.exec(select(User)).first() is None


def test_login_sync_and_isolation(session: Session) -> None:
    local = User(display_name="Jane", email=CLAIMS["email"])
    session.add(local)
    uid = _login(session)
    assert uid != local.id
    assert effective_groups(session, uid) == {"Administrators"}
    assert _login(session, iss="https://other.example.org") != uid
    assert _login(session, sub="43") != uid
    assert _login(session, name="Changed", email=None, groups=[]) == uid
    user = session.get(User, uid)
    assert user.display_name == "Changed" and user.email is None
    assert effective_groups(session, uid) == set()
    user.is_active = False
    with pytest.raises(PermissionError):
        _login(session)


def test_invalid_groups_roll_back_first_login(app_database: Engine) -> None:
    with (
        pytest.raises(ValueError, match="invalid_oidc_groups_claim"),
        Session(app_database) as db,
        db.begin(),
    ):
        _login(db, groups="Administrators")
    with Session(app_database) as db:
        for model in (User, Identity, LoginSession, ProviderCredential):
            assert db.exec(select(model)).first() is None


def test_simultaneous_first_login(app_database: Engine) -> None:
    ready = Barrier(2, timeout=10)

    def attempt(_: int) -> UUID:
        with Session(app_database) as db, db.begin():
            db.connection()
            ready.wait()
            return _login(db)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(attempt, range(2))
    assert first == second
    with Session(app_database) as db:
        assert db.exec(select(User)).one().id == first
        assert db.exec(select(Identity)).one().user_id == first
        assert len(db.exec(select(LoginSession)).all()) == 2
