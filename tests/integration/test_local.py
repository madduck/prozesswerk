"""T-08: local authentication and independent failure budgets."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from threading import Barrier
from unittest.mock import patch

from argon2 import PasswordHasher
from pydantic import SecretBytes
from sqlalchemy import Engine
from sqlmodel import Session, select

from prozesswerk.auth.bootstrap import bootstrap
from prozesswerk.auth.local import LocalLogin, Refusal
from prozesswerk.auth.sessions import Tokens
from prozesswerk.config.auth import LoginLimits
from prozesswerk.config.session import SessionConfig
from prozesswerk.db.identity import User
from prozesswerk.db.sessions import LoginSession

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
CONFIG = SessionConfig(
    signing_key=SecretBytes(b"test-only-" * 4), session_ttl=timedelta(days=1)
)
LIMITS = LoginLimits(per_username=2, per_ip=3, window=timedelta(minutes=1))
IP = ip_address("2001:db8::1")
OTHER = ip_address("2001:db8::2")


def test_t08_password_parity_and_inactive_user(session: Session) -> None:
    login = LocalLogin(LIMITS, CONFIG)
    uid = bootstrap(session, "jane", "correct", at=NOW)
    with patch.object(
        PasswordHasher, "verify", autospec=True, side_effect=PasswordHasher.verify
    ) as verify:
        for name in ["unknown", "jane"]:
            assert (
                login.authenticate(session, name, "wrong", IP, at=NOW)
                == Refusal.invalid
            )
        assert verify.call_count == 2
        assert verify.call_args_list[0].args[1] != verify.call_args_list[1].args[1]
    session.get(User, uid).is_active = False
    assert login.authenticate(session, "jane", "correct", IP, at=NOW) == Refusal.invalid
    assert session.exec(select(LoginSession)).first() is None


def test_t08_both_limits_and_expiry(session: Session) -> None:
    login = LocalLogin(LIMITS, CONFIG)
    uid = bootstrap(session, "jane", "correct", at=NOW)
    for _ in range(2):
        assert (
            login.authenticate(session, "jane", "wrong", IP, at=NOW) == Refusal.invalid
        )
    assert (
        login.authenticate(session, "jane", "correct", OTHER, at=NOW) == Refusal.limited
    )
    assert login.authenticate(session, "alex", "wrong", IP, at=NOW) == Refusal.invalid
    assert login.authenticate(session, "joe", "wrong", IP, at=NOW) == Refusal.limited
    assert login.authenticate(session, "joe", "wrong", OTHER, at=NOW) == Refusal.invalid
    pair = login.authenticate(session, "jane", "correct", IP, at=NOW + LIMITS.window)
    assert isinstance(pair, Tokens)
    assert session.exec(select(LoginSession.user_id)).one() == uid


def test_t08_concurrent_failures_share_budget(app_database: Engine) -> None:
    login = LocalLogin(LIMITS, CONFIG)
    ready = Barrier(3, timeout=10)

    def attempt(n: int) -> Tokens | Refusal:
        with Session(app_database) as db, db.begin():
            db.connection()
            ready.wait()
            return login.authenticate(
                db, "jane", "wrong", ip_address(f"2001:db8::{n}"), at=NOW
            )

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(attempt, range(1, 4)))
    assert results.count(Refusal.invalid) == 2
    assert results.count(Refusal.limited) == 1
