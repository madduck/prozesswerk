"""Local authentication API for bearer clients."""

from collections.abc import Callable, Coroutine
from datetime import datetime
from http import HTTPStatus
from ipaddress import ip_address
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import Engine
from sqlmodel import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Message

from ..auth.groups import effective_groups
from ..auth.local import LocalLogin, Refusal
from ..auth.sessions import (
    RequestConflict,
    Tokens,
    logout,
    refresh_local,
    revoke_user_sessions,
)
from ..auth.tokens import Access, verify_access
from ..config.auth import AuthConfig
from ..config.cleanup import CleanupConfig
from ..config.session import SessionConfig
from ..db.identity import User
from .schemas import (
    CurrentUser,
    LocalCredentials,
    RefreshRequest,
    RevokeRequest,
    RevokeResult,
    TokenPair,
)


class AuthRoute(APIRoute):
    """Check the custom header and bound input before FastAPI decodes JSON."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """Count actual bytes, including streamed requests without Content-Length."""
        handler = super().get_route_handler()

        async def bounded(request: Request) -> Response:
            if (
                request.method == "POST"
                and request.headers.get("X-Prozesswerk-Request") != "1"
            ):
                raise HTTPException(403)
            remaining = 64 * 1024

            async def receive() -> Message:
                nonlocal remaining
                message = await request.receive()
                remaining -= len(message.get("body", b""))
                if remaining < 0:
                    raise HTTPException(413)
                return message

            return await handler(Request(request.scope, receive))

        return bounded


def _problem(status: int, **details: object) -> JSONResponse:
    return JSONResponse(
        {
            "type": "about:blank",
            "title": HTTPStatus(status).phrase,
            "status": status,
            **details,
        },
        status_code=status,
        media_type="application/problem+json",
        headers={"Cache-Control": "no-store"},
    )


def _pair(tokens: Tokens, response: Response) -> TokenPair:
    response.headers["Cache-Control"] = "no-store"
    return TokenPair(
        access_token=tokens.access_token, refresh_token=tokens.refresh_token
    )


def create_app(
    engine: Engine,
    auth: AuthConfig,
    sessions: SessionConfig,
    *,
    clock: Callable[[], datetime],
    cleanup: CleanupConfig | None = None,
) -> FastAPI:
    """Construct the local-only application with a caller-owned engine and clock."""
    if not auth.local_enabled or auth.limits is None:
        raise ValueError("local_login_and_limits_required")
    retention = (cleanup or CleanupConfig()).idempotency_retention
    login = LocalLogin(auth.limits, sessions)
    app = FastAPI(title="prozesswerk", docs_url=None, redoc_url=None)
    app.router.route_class = AuthRoute

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _problem(exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = {str(error["loc"][-1]): error["type"] for error in exc.errors()}
        return _problem(422, fields=fields)

    def current_user(request: Request) -> Access:
        scheme, _, value = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer":
            raise HTTPException(401)
        access = verify_access(sessions, value, at=clock())
        if access is None:
            raise HTTPException(401)
        return access

    @app.post("/api/v1/auth/local/login")
    def local_login(
        body: LocalCredentials, request: Request, response: Response
    ) -> TokenPair:
        if request.client is None:
            raise HTTPException(400)
        with Session(engine) as db, db.begin():
            result = login.authenticate(
                db,
                body.username,
                body.password,
                ip_address(request.client.host),
                at=clock(),
            )
        if isinstance(result, Refusal):
            raise HTTPException(429 if result is Refusal.limited else 401)
        return _pair(result, response)

    @app.post("/api/v1/auth/refresh")
    def refresh(body: RefreshRequest, response: Response) -> TokenPair:
        with Session(engine) as db, db.begin():
            pair = refresh_local(
                db, sessions, body.refresh_token, at=clock(), enabled=auth.local_enabled
            )
        if pair is None:
            raise HTTPException(401)
        return _pair(pair, response)

    @app.get("/api/v1/auth/me")
    def me(access: Annotated[Access, Depends(current_user)]) -> CurrentUser:
        with Session(engine) as db:
            user = db.get(User, access.user_id)
            if user is None:
                raise HTTPException(401)
            groups = effective_groups(db, user.id)
            return CurrentUser(
                id=user.id,
                display_name=user.display_name,
                email=user.email,
                groups=sorted(groups),
                is_admin="Administrators" in groups,
            )

    @app.post("/api/v1/auth/logout", status_code=204)
    def end_session(access: Annotated[Access, Depends(current_user)]) -> None:
        with Session(engine) as db, db.begin():
            logout(db, access, at=clock())

    @app.post("/api/v1/users/{user_id}/sessions/revoke")
    def revoke(
        user_id: UUID,
        body: RevokeRequest,
        access: Annotated[Access, Depends(current_user)],
        key: Annotated[
            str,
            Header(
                alias="Idempotency-Key", min_length=1, max_length=255, pattern=r"\S"
            ),
        ],
    ) -> RevokeResult:
        try:
            with Session(engine) as db, db.begin():
                count = revoke_user_sessions(
                    db,
                    access.user_id,
                    user_id,
                    body.reason,
                    at=clock(),
                    key=key,
                    retention=retention,
                )
        except PermissionError:
            raise HTTPException(403) from None
        except LookupError:
            raise HTTPException(404) from None
        except RequestConflict:
            raise HTTPException(409) from None
        return RevokeResult(revoked=count)

    return app
