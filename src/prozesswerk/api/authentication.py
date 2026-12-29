"""Request and WebSocket authentication without a session lookup."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException, Request, WebSocket, WebSocketException
from starlette.requests import HTTPConnection

from ..auth.tokens import Access, verify_access
from ..config.auth import trusted_origin
from ..config.session import SessionConfig

ACCESS_COOKIE = "__Host-pw-access"


@dataclass(frozen=True)
class Authentication:
    """Share engine verification while enforcing transport-specific rules."""

    sessions: SessionConfig
    clock: Callable[[], datetime]
    origins: frozenset[str]

    def _verify(self, connection: HTTPConnection) -> Access | None:
        headers = connection.headers.getlist("authorization")
        if headers:
            scheme, _, value = headers[0].partition(" ")
            if len(headers) != 1 or scheme.lower() != "bearer":
                return None
        else:
            value = connection.cookies.get(ACCESS_COOKIE, "")
        return verify_access(self.sessions, value, at=self.clock())

    def current_user(self, request: Request) -> Access:
        """Require a signed engine access token on an HTTP request."""
        access = self._verify(request)
        if access is None:
            raise HTTPException(401)
        # The request log names the caller, see api/__init__.py.
        request.state.actor = str(access.user_id)
        return access

    async def socket(self, ws: WebSocket) -> AsyncGenerator[Access, None]:
        """Reject unsafe upgrades and interrupt the handler at token expiry."""
        if ws.scope["query_string"]:
            raise WebSocketException(1008)
        if "authorization" not in ws.headers:
            origins = ws.headers.getlist("origin")
            if len(origins) != 1 or not trusted_origin(origins[0], self.origins):
                raise WebSocketException(1008)
        access = self._verify(ws)
        if access is None:
            raise WebSocketException(1008)
        deadline = asyncio.timeout((access.expires_at - self.clock()).total_seconds())
        try:
            async with deadline:
                yield access
        except TimeoutError:
            if not deadline.expired():
                raise
            await ws.close(code=4401)
