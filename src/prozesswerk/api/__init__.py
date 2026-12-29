"""Authentication API for browser and bearer clients."""

import logging
from collections.abc import Callable, Coroutine
from datetime import datetime
from http import HTTPStatus
from ipaddress import ip_address
from typing import Annotated, Any, Literal
from uuid import UUID

import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import Engine
from sqlmodel import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.types import Message

from ..auth import device
from ..auth.credentials import CredentialKeys
from ..auth.groups import effective_groups
from ..auth.local import LocalLogin, Refusal
from ..auth.provider import FederatedLogin, Federation
from ..auth.sessions import (
    RequestConflict,
    Tokens,
    logout,
    refresh_session,
    revoke_user_sessions,
)
from ..auth.tokens import Access
from ..config.auth import AuthConfig
from ..config.bundle import BundleConfig
from ..config.cleanup import CleanupConfig
from ..config.session import SessionConfig
from ..db.audit import system_events
from ..db.engine import database_ready
from ..db.identity import LocalCredential, User
from ..notifications.targets import Resolver, system_resolver
from ..schemas import (
    AuditEntry,
    CurrentUser,
    DevicePoll,
    DeviceStart,
    LocalCredentials,
    Pending,
    RefreshRequest,
    RevokeRequest,
    RevokeResult,
    SignInMethods,
    SystemEvents,
    TokenPair,
)
from .administration import register_administration
from .authentication import ACCESS_COOKIE, Authentication
from .browser import BrowserCORS, register_browser
from .definitions import register_definitions
from .directory import register_directory
from .preferences import register_preferences
from .problems import problem_type, problems
from .webhooks import register_webhooks
from .work import register_work

_DEFINITION_UPLOADS = {"/api/v1/definitions", "/api/v1/definitions/validate"}
logger = logging.getLogger(__name__)
# Renewals and device-login polls run on a timer. Sign-ins are logged in sessions.
_TIMER_PATHS = frozenset({"/api/v1/auth/refresh", "/api/v1/auth/cli/token"})
_CHANGES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class AuthRoute(APIRoute):
    """Check the custom header and bound input before FastAPI decodes JSON."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """Count actual bytes, including streamed requests without Content-Length."""
        handler = super().get_route_handler()

        async def bounded(request: Request) -> Response:
            if (
                request.method in {"POST", "PUT", "PATCH", "DELETE"}
                and request.headers.get("X-Prozesswerk-Request") != "1"
            ):
                raise HTTPException(403)
            remaining = (
                BundleConfig().max_bundle_bytes
                if self.path in _DEFINITION_UPLOADS and request.method == "POST"
                else 64 * 1024
            )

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


REFRESH_COOKIE = "__Host-pw-refresh"
SessionMode = Annotated[
    Literal["cookie", "bearer"], Header(alias="X-Prozesswerk-Session")
]


def _set_cookies(tokens: Tokens, response: Response) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        tokens.access_token,
        secure=True,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        secure=True,
        httponly=True,
        samesite="lax",
    )


def _pair(tokens: Tokens, response: Response, mode: str) -> TokenPair | Response:
    response.headers["Cache-Control"] = "no-store"
    if mode == "cookie":
        response.status_code = 204
        _set_cookies(tokens, response)
        return response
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
    federation: Federation | None = None,
    secrets: CredentialKeys | None = None,
    provider_transport: httpx2.BaseTransport | None = None,
    data_engine: Engine | None = None,
    resolver: Resolver | None = None,
) -> FastAPI:
    """Construct the application with a caller-owned engine and clock."""
    login = None
    if auth.local_enabled:
        login = LocalLogin(auth.limits, sessions)
    elif federation is None:
        raise ValueError("login_method_required")
    retention = (cleanup or CleanupConfig()).idempotency_retention
    app = FastAPI(title="prozesswerk", docs_url=None, redoc_url=None)
    app.router.route_class = AuthRoute
    if auth.browser_origins:
        app.add_middleware(
            BrowserCORS,
            allow_origins=tuple(auth.browser_origins),
            allow_credentials=True,
            allow_methods=("GET", "POST", "PUT", "PATCH", "DELETE"),
            allow_headers=(
                "Content-Type",
                "Idempotency-Key",
                "X-Prozesswerk-Request",
                "X-Prozesswerk-Session",
                "Authorization",
            ),
        )
    oidc = FederatedLogin(federation, provider_transport) if federation else None
    register_browser(
        app,
        engine,
        sessions,
        clock,
        auth.local_enabled,
        auth.browser_origins,
        oidc,
        _set_cookies,
    )

    @app.get("/healthz", response_class=Response)
    def alive() -> Response:
        return Response(headers={"Cache-Control": "no-store"})

    @app.get("/readyz", response_class=Response, responses={503: {}})
    def ready() -> Response:
        return Response(
            status_code=200 if database_ready(engine) else 503,
            headers={"Cache-Control": "no-store"},
        )

    @app.middleware("http")
    async def log_changes(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        if request.method in _CHANGES and request.url.path not in _TIMER_PATHS:
            actor = getattr(request.state, "actor", "anonymous")
            logger.info(
                "%s %s %s -> %d",
                actor,
                request.method,
                request.url.path,
                response.status_code,
            )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict):
            return _problem(exc.status_code, **exc.detail)
        return _problem(exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = {str(error["loc"][-1]): error["type"] for error in exc.errors()}
        return _problem(422, type=problem_type("invalid_request"), fields=fields)

    own_origin = {auth.origin} if auth.origin else set()
    authentication = Authentication(sessions, clock, auth.browser_origins | own_origin)
    app.state.authentication = authentication
    enabled_providers = {"local"} if auth.local_enabled else set()
    if federation:
        enabled_providers.add(f"oidc:{federation.provider.issuer}")
    register_administration(
        app,
        engine,
        authentication,
        clock,
        frozenset(enabled_providers),
        retention,
        login,
        auth.password_min_length,
    )
    register_definitions(app, engine, authentication, clock, retention)
    register_directory(app, engine, authentication)
    register_preferences(app, engine, authentication)
    register_work(app, engine, authentication, clock, retention, data_engine)
    if secrets is not None:
        register_webhooks(
            app,
            engine,
            authentication,
            clock,
            secrets,
            resolver or system_resolver,
        )
    current_user = authentication.current_user

    if login is not None:

        @app.post(
            "/api/v1/auth/local/login",
            response_model=TokenPair,
            responses={204: {}, **problems(400, 401, 422, 429)},
        )
        def local_login(
            body: LocalCredentials,
            request: Request,
            response: Response,
            mode: SessionMode = "bearer",
        ) -> TokenPair | Response:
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
            return _pair(result, response, mode)

    @app.post(
        "/api/v1/auth/refresh",
        response_model=TokenPair,
        responses={204: {}, **problems(400, 401, 422)},
    )
    def refresh(
        request: Request,
        response: Response,
        body: RefreshRequest | None = None,
        mode: SessionMode = "bearer",
    ) -> TokenPair | Response:
        if mode == "cookie":
            if body is not None:
                raise HTTPException(400)
            token = request.cookies.get(REFRESH_COOKIE, "")
            if not token:
                raise HTTPException(401)
        else:
            if body is None:
                raise HTTPException(422)
            token = body.refresh_token
        with Session(engine) as db, db.begin():
            pair = refresh_session(
                db,
                sessions,
                token,
                clock=clock,
                local_enabled=auth.local_enabled,
                oidc=oidc,
            )
        if pair is None:
            raise HTTPException(401)
        return _pair(pair, response, mode)

    def require_oidc() -> FederatedLogin:
        if oidc is None:
            raise HTTPException(404)
        return oidc

    @app.post("/api/v1/auth/cli/device", responses=problems(501, 503))
    def device_start(
        response: Response, provider: Annotated[FederatedLogin, Depends(require_oidc)]
    ) -> DeviceStart:
        try:
            grant = provider.provider.start_device()
        except (httpx2.HTTPError, ValueError):
            raise HTTPException(503) from None
        if grant is None:
            raise HTTPException(501)
        with Session(engine) as db, db.begin():
            ticket = device.start(db, provider, grant, at=clock())
        response.headers["Cache-Control"] = "no-store"
        return DeviceStart(
            ticket=ticket,
            verification_uri=grant.verification_uri,
            verification_uri_complete=grant.verification_uri_complete,
            user_code=grant.user_code,
            interval=grant.interval,
            expires_in=grant.expires_in,
        )

    @app.post(
        "/api/v1/auth/cli/token",
        response_model=TokenPair,
        responses={202: {"model": Pending}, **problems(401, 422)},
    )
    def device_token(
        body: DevicePoll,
        response: Response,
        provider: Annotated[FederatedLogin, Depends(require_oidc)],
    ) -> TokenPair | Response:
        with Session(engine) as db, db.begin():
            result = device.poll(db, provider, sessions, body.ticket, clock=clock)
        if result is None:
            raise HTTPException(401)
        if isinstance(result, int):
            return JSONResponse(
                Pending(interval=result).model_dump(),
                status_code=202,
                headers={"Cache-Control": "no-store"},
            )
        return _pair(result, response, "bearer")

    @app.get("/api/v1/auth/methods")
    def methods() -> SignInMethods:
        return SignInMethods(
            oidc=federation is not None,
            local=auth.local_enabled,
            password_min_length=auth.password_min_length,
        )

    @app.get("/api/v1/auth/me", responses=problems(401))
    def me(
        access: Annotated[Access, Depends(current_user)], response: Response
    ) -> CurrentUser:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine) as db:
            user = db.get(User, access.user_id)
            if user is None:
                raise HTTPException(401)
            groups = effective_groups(db, user.id)
            has_local = login is not None and (
                db.get(LocalCredential, user.id) is not None
            )
            return CurrentUser(
                id=user.id,
                display_name=user.display_name,
                email=user.email,
                groups=sorted(groups),
                is_admin="Administrators" in groups,
                has_local_password=has_local,
                locale=user.locale,
            )

    @app.post("/api/v1/auth/logout", status_code=204, responses=problems(401))
    def end_session(
        access: Annotated[Access, Depends(current_user)],
        request: Request,
        response: Response,
    ) -> None:
        with Session(engine) as db, db.begin():
            logout(db, access, at=clock())
        if "authorization" not in request.headers:
            for name in (ACCESS_COOKIE, REFRESH_COOKIE):
                response.delete_cookie(name, secure=True, httponly=True)

    @app.get("/api/v1/system-events", responses=problems(401, 403, 422))
    def events(
        access: Annotated[Access, Depends(current_user)],
        response: Response,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        cursor: UUID | None = None,
    ) -> SystemEvents:
        with Session(engine) as db:
            if "Administrators" not in effective_groups(db, access.user_id):
                raise HTTPException(403)
            try:
                rows, next_cursor = system_events(db, limit, cursor)
            except ValueError:
                raise HTTPException(422) from None
            response.headers["Cache-Control"] = "no-store"
            return SystemEvents(
                items=[AuditEntry.model_validate(row) for row in rows],
                next_cursor=next_cursor,
            )

    @app.post(
        "/api/v1/users/{user_id}/sessions/revoke",
        responses=problems(401, 403, 404, 409, 422),
    )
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
        except RequestConflict as error:
            raise HTTPException(
                409, detail={"type": problem_type(error.problem)}
            ) from None
        return RevokeResult(revoked=count)

    return app
