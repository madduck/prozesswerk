"""Routes for the webhooks of a deployment (ADR-0112)."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from sqlalchemy import Engine
from sqlmodel import Session

from ..auth.credentials import CredentialKeys
from ..auth.sessions import RequestConflict
from ..auth.tokens import Access
from ..notifications import registry
from ..notifications.targets import Resolver, UnsafeTarget
from ..schemas import (
    WebhookChange,
    WebhookDeclarationList,
    WebhookList,
    WebhookName,
    WebhookResult,
    WebhookView,
)
from .authentication import Authentication
from .problems import problem_type, problems

Limit = Annotated[int, Query(ge=1, le=200)]


@contextmanager
def _rejections() -> Iterator[None]:
    """Report every refusal of a webhook request as a problem."""
    try:
        yield
    except PermissionError:
        raise HTTPException(403) from None
    except LookupError:
        raise HTTPException(404) from None
    except RequestConflict as error:
        raise HTTPException(409, detail={"type": problem_type(error.problem)}) from None
    except UnsafeTarget:
        raise HTTPException(
            422, detail={"type": problem_type("webhook_target_refused")}
        ) from None
    except registry.UnknownProcess:
        raise HTTPException(
            422, detail={"type": problem_type("webhook_process_unknown")}
        ) from None
    except registry.SecretRequired as error:
        raise HTTPException(
            422,
            detail={
                "type": problem_type("webhook_secret_required"),
                "field": str(error),
            },
        ) from None
    except ValueError:
        raise HTTPException(422) from None


def register_webhooks(
    app: FastAPI,
    engine: Engine,
    authentication: Authentication,
    clock: Callable[[], datetime],
    keys: CredentialKeys,
    resolve: Resolver,
) -> None:
    """Register the webhook routes, which need the key ring for secrets."""
    current = authentication.current_user

    @app.get("/api/v1/webhooks", responses=problems(401, 403, 422))
    def list_webhooks(
        access: Annotated[Access, Depends(current)],
        response: Response,
        limit: Limit = 50,
        cursor: str | None = None,
    ) -> WebhookList:
        response.headers["Cache-Control"] = "no-store"
        with _rejections(), Session(engine) as db:
            return registry.page(db, access.user_id, limit, cursor)

    @app.get("/api/v1/webhook-declarations", responses=problems(401, 403, 422))
    def list_declarations(
        access: Annotated[Access, Depends(current)],
        response: Response,
        limit: Limit = 50,
        cursor: str | None = None,
    ) -> WebhookDeclarationList:
        response.headers["Cache-Control"] = "no-store"
        with _rejections(), Session(engine) as db:
            return registry.declarations(db, access.user_id, limit, cursor)

    @app.get("/api/v1/webhooks/{name}", responses=problems(401, 403, 404, 422))
    def show_webhook(
        name: WebhookName,
        access: Annotated[Access, Depends(current)],
        response: Response,
    ) -> WebhookView:
        response.headers["Cache-Control"] = "no-store"
        with _rejections(), Session(engine) as db:
            return registry.show(db, access.user_id, name)

    @app.put("/api/v1/webhooks/{name}", responses=problems(401, 403, 404, 409, 422))
    def save_webhook(
        name: WebhookName,
        body: WebhookChange,
        access: Annotated[Access, Depends(current)],
        response: Response,
        create: bool = False,
    ) -> WebhookResult:
        response.headers["Cache-Control"] = "no-store"
        with _rejections(), Session(engine) as db, db.begin():
            view, secret = registry.save(
                db, access.user_id, name, body, create, keys, resolve, clock()
            )
        response.status_code = 201 if create else 200
        return WebhookResult(**view.model_dump(), secret=secret)

    @app.delete(
        "/api/v1/webhooks/{name}",
        status_code=204,
        responses=problems(401, 403, 404, 422),
    )
    def delete_webhook(
        name: WebhookName, access: Annotated[Access, Depends(current)]
    ) -> None:
        with _rejections(), Session(engine) as db, db.begin():
            registry.delete(db, access.user_id, name, clock())
