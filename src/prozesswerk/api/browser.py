"""Browser-only login redirects and the authentication chooser."""

from collections.abc import Callable
from datetime import datetime, timedelta
from functools import lru_cache
from gettext import gettext as _
from hashlib import sha256
from html import escape
from secrets import token_urlsafe
from urllib.parse import unquote, urlencode

import httpx2
import jwt
from authlib.common.errors import AuthlibBaseError  # type: ignore[import-untyped]
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import Engine, delete
from sqlmodel import Session, col

from ..auth.oidc import IDTokens
from ..auth.provider import Federation, Provider
from ..auth.sessions import Tokens, issue_oidc
from ..config.session import SessionConfig
from ..db.login import LoginAttempt

_COOKIE = "__Host-pw-login"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def _chooser(local: bool, oidc: bool, target: str) -> HTMLResponse:
    nonce = token_urlsafe(24)
    headers = {
        **_HEADERS,
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    }
    page = (
        '<!doctype html><meta charset="utf-8"><title>'
        + escape(_("Sign in"))
        + "</title>"
    )
    if oidc:
        url = "/api/v1/auth/login?" + urlencode({"return_to": target})
        page += f'<a href="{escape(url)}">{escape(_("Sign in with OIDC"))}</a>'
    if local:
        page += (
            f'''<form method="post" data-target="{escape(target)}">
<label>{escape(_("Username"))}<input name="username" autocomplete="username" required></label>
<label>{escape(_("Password"))}<input name="password" type="password" autocomplete="current-password" required></label>
<button>{escape(_("Sign in"))}</button><p hidden role="alert">{escape(_("Sign-in failed. Try again."))}</p></form>
<script nonce="{nonce}">'''
            + """
const form = document.querySelector('form');
form.addEventListener('submit', async event => {
  event.preventDefault();
  const result = await fetch('/api/v1/auth/local/login', {
    method: 'POST', redirect: 'error',
    headers: {'Content-Type':'application/json','X-Prozesswerk-Request':'1','X-Prozesswerk-Session':'cookie'},
    body: JSON.stringify(Object.fromEntries(new FormData(form)))
  });
  if (result.status === 204) location.replace(form.dataset.target);
  else form.querySelector('p').hidden = false;
});
</script>"""
        )
    return HTMLResponse(page, headers=headers)


def _digest(config: Federation, state: str, verifier: str) -> bytes:
    return sha256(
        repr(
            (config.provider.issuer, config.provider.client_id, state, verifier)
        ).encode()
    ).digest()


def register_browser(
    app: FastAPI,
    engine: Engine,
    sessions: SessionConfig,
    clock: Callable[[], datetime],
    local: bool,
    config: Federation | None,
    transport: httpx2.BaseTransport | None,
    set_cookies: Callable[[Tokens, Response], None],
) -> None:
    """Install the browser entry point without depending on provider availability at startup."""

    @lru_cache(maxsize=1)
    def discover() -> tuple[Provider, IDTokens]:
        assert config is not None
        settings = config.provider
        provider = Provider.discover(settings, transport=transport)
        return provider, IDTokens(
            settings.issuer,
            settings.client_id,
            jwt.PyJWKClient(provider.metadata.jwks_uri, timeout=5),
        )

    @app.get("/api/v1/auth/login")
    def begin(return_to: str = "/", all: str = "") -> Response:
        decoded = unquote(return_to)
        if (
            not return_to.startswith("/")
            or decoded.startswith("//")
            or "\\" in decoded
            or any(ord(c) < 32 for c in decoded)
        ):
            raise HTTPException(400)
        if config is None or all == "1":
            return _chooser(local, config is not None, return_to)
        state, nonce, verifier = token_urlsafe(32), token_urlsafe(32), token_urlsafe(48)
        try:
            provider, _ = discover()
            url = provider.authorize(state=state, nonce=nonce, verifier=verifier)
        except (httpx2.HTTPError, ValueError, AuthlibBaseError):
            raise HTTPException(503) from None
        now = clock()
        with Session(engine) as db, db.begin():
            db.execute(delete(LoginAttempt).where(col(LoginAttempt.expires_at) <= now))
            db.add(
                LoginAttempt(
                    digest=_digest(config, state, verifier),
                    nonce=nonce,
                    return_to=return_to,
                    expires_at=now + timedelta(minutes=10),
                )
            )
        response = RedirectResponse(url, status_code=303, headers=_HEADERS)
        response.set_cookie(
            _COOKIE, verifier, max_age=600, secure=True, httponly=True, samesite="lax"
        )
        return response

    @app.get("/api/v1/auth/callback")
    def callback(request: Request, state: str, code: str) -> Response:
        if config is None:
            raise HTTPException(404)
        verifier = request.cookies.get(_COOKIE, "")
        with Session(engine) as db, db.begin():
            attempt = db.execute(
                delete(LoginAttempt)
                .where(col(LoginAttempt.digest) == _digest(config, state, verifier))
                .returning(
                    col(LoginAttempt.nonce),
                    col(LoginAttempt.return_to),
                    col(LoginAttempt.expires_at),
                )
            ).one_or_none()
        if attempt is None or attempt.expires_at <= clock():
            raise HTTPException(400)
        try:
            provider, ids = discover()
            upstream = provider.exchange(code, verifier)
            claims = ids.login(
                upstream.id_token.get_secret_value(), nonce=attempt.nonce, at=clock()
            )
            with Session(engine) as db, db.begin():
                tokens = issue_oidc(
                    db,
                    sessions,
                    config.groups,
                    config.keys,
                    claims,
                    upstream.refresh_token.get_secret_value(),
                    at=clock(),
                )
        except (httpx2.HTTPError, jwt.PyJWKClientConnectionError):
            raise HTTPException(503) from None
        except (jwt.PyJWTError, ValueError, AuthlibBaseError, PermissionError):
            raise HTTPException(401) from None
        response = RedirectResponse(
            attempt.return_to, status_code=303, headers=_HEADERS
        )
        response.delete_cookie(_COOKIE, secure=True, httponly=True)
        set_cookies(tokens, response)
        return response
