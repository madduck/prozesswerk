"""Administrator routes for deployment webhook bindings (ADR-0049, ADR-0093)."""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.credentials import CredentialKeys
from ..auth.tokens import Access
from ..notifications.bindings import Binding, bind, bindings, unbind
from ..notifications.targets import Resolver, UnsafeTarget
from .authentication import Authentication
from .problems import problem_type, problems
from .schemas import (
    WebhookBindingList,
    WebhookBindingRequest,
    WebhookBindingResult,
    WebhookBindingView,
)


def _view(binding: Binding) -> WebhookBindingView:
    return WebhookBindingView(
        process=binding.process,
        name=binding.name,
        events=list(binding.events),
        status="bound" if binding.url is not None else "unbound",
        url=binding.url,
    )


def register_webhooks(
    app: FastAPI,
    engine: Engine,
    authentication: Authentication,
    clock: Callable[[], datetime],
    keys: CredentialKeys,
    resolve: Resolver,
) -> None:
    """Register the binding routes, which need the key ring for secrets."""
    current = authentication.current_user

    @app.get("/api/v1/webhook-bindings", responses=problems(401, 403, 422))
    def list_bindings(
        access: Annotated[Access, Depends(current)],
        response: Response,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        cursor: str | None = None,
    ) -> WebhookBindingList:
        response.headers["Cache-Control"] = "no-store"
        try:
            with Session(engine) as db:
                items, following = bindings(db, access.user_id, limit, cursor)
        except PermissionError:
            raise HTTPException(403) from None
        except ValueError:
            raise HTTPException(422) from None
        return WebhookBindingList(
            items=[_view(item) for item in items], next_cursor=following
        )

    @app.put(
        "/api/v1/webhook-bindings/{process}/{name}",
        responses=problems(401, 403, 404, 422),
    )
    def set_binding(
        process: str,
        name: str,
        body: WebhookBindingRequest,
        access: Annotated[Access, Depends(current)],
        response: Response,
    ) -> WebhookBindingResult:
        response.headers["Cache-Control"] = "no-store"
        try:
            with Session(engine) as db, db.begin():
                result = bind(
                    db, access.user_id, process, name, body.url, keys, resolve, clock()
                )
        except PermissionError:
            raise HTTPException(403) from None
        except LookupError:
            raise HTTPException(404) from None
        except UnsafeTarget:
            raise HTTPException(
                422, detail={"type": problem_type("webhook_target_refused")}
            ) from None
        response.status_code = 201 if result.secret is not None else 200
        return WebhookBindingResult(**_view(result).model_dump(), secret=result.secret)

    @app.delete(
        "/api/v1/webhook-bindings/{process}/{name}",
        status_code=204,
        responses=problems(401, 403, 404),
    )
    def remove_binding(
        process: str, name: str, access: Annotated[Access, Depends(current)]
    ) -> None:
        try:
            with Session(engine) as db, db.begin():
                unbind(db, access.user_id, process, name)
        except PermissionError:
            raise HTTPException(403) from None
        except LookupError:
            raise HTTPException(404) from None
