"""Browser-only login redirects and the authentication chooser."""

import re
from collections.abc import Callable
from datetime import datetime, timedelta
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
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.types import Receive, Scope, Send

from ..auth.provider import FederatedLogin, Federation
from ..auth.sessions import Tokens, issue_oidc
from ..config.auth import trusted_origin
from ..config.oidc import checked_callback
from ..config.session import SessionConfig
from ..db.login import LoginAttempt
from .problems import problems

_COOKIE = "__Host-pw-login"
_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class BrowserCORS(CORSMiddleware):
    """Keep even preflight headers off other routes and untrusted origins."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/v1/"):
            origins = Headers(scope=scope).getlist("origin")
            if len(origins) == 1 and trusted_origin(origins[0], self.allow_origins):
                await super().__call__(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _chooser(local: bool, oidc: bool, target: str, callback: str) -> HTMLResponse:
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
        url = "/api/v1/auth/login?" + urlencode(
            {"return_to": target, "callback": callback}
        )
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
    origins: frozenset[str],
    login: FederatedLogin | None,
    set_cookies: Callable[[Tokens, Response], None],
) -> None:
    """Install the browser entry point without depending on provider availability at startup."""

    @app.get("/api/v1/auth/login", responses=problems(400, 422, 503))
    def begin(return_to: str = "/", all: str = "", callback: str = "") -> Response:
        path = return_to
        # Compare the raw authority before any URL parser can normalise it.
        if origin := re.match(r"https?://[^/?#]*", return_to):
            if not trusted_origin(origin[0], origins):
                raise HTTPException(400)
            path = return_to[origin.end() :]
        elif not path.startswith("/"):
            raise HTTPException(400)
        decoded = unquote(path)
        if (
            decoded.startswith("//")
            or "\\" in decoded
            or any(ord(c) < 32 for c in decoded)
        ):
            raise HTTPException(400)
        if login is None or all == "1":
            return _chooser(local, login is not None, return_to, callback)
        config = login.config
        try:
            redirect_uri = checked_callback(callback)
        except ValueError:
            raise HTTPException(400) from None
        state, nonce, verifier = token_urlsafe(32), token_urlsafe(32), token_urlsafe(48)
        try:
            url = login.provider.authorize(
                state=state, nonce=nonce, verifier=verifier, redirect_uri=redirect_uri
            )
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
                    redirect_uri=redirect_uri,
                    expires_at=now + timedelta(minutes=10),
                )
            )
        response = RedirectResponse(url, status_code=303, headers=_HEADERS)
        response.set_cookie(
            _COOKIE, verifier, max_age=600, secure=True, httponly=True, samesite="lax"
        )
        return response

    @app.get("/api/v1/auth/callback", responses=problems(400, 401, 404, 422, 503))
    def callback(request: Request, state: str, code: str) -> Response:
        if login is None:
            raise HTTPException(404)
        config = login.config
        verifier = request.cookies.get(_COOKIE, "")
        with Session(engine) as db, db.begin():
            attempt = db.execute(
                delete(LoginAttempt)
                .where(col(LoginAttempt.digest) == _digest(config, state, verifier))
                .returning(
                    col(LoginAttempt.nonce),
                    col(LoginAttempt.return_to),
                    col(LoginAttempt.redirect_uri),
                    col(LoginAttempt.expires_at),
                )
            ).one_or_none()
        if attempt is None or attempt.expires_at <= clock():
            raise HTTPException(400)
        try:
            upstream = login.provider.exchange(code, verifier, attempt.redirect_uri)
            claims = login.ids.login(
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
