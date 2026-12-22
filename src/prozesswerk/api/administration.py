"""Administrator-only user and group routes."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
from ipaddress import ip_address
from typing import Annotated, TypeVar
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy import Engine, func
from sqlalchemy.exc import NoResultFound
from sqlmodel import Session, select

from ..auth import administration
from ..auth.local import LocalLogin, Refusal
from ..auth.tokens import Access
from ..db.identity import Group, LocalCredential, User
from ..db.runs import CommandReceipt
from .admin_schemas import (
    CreateGroup,
    DeactivateRequest,
    DisplayNameChange,
    GroupName,
    GroupPage,
    GroupView,
    MemberRef,
    MembershipRef,
    MembershipResult,
    PasswordChange,
    UserEntry,
    UserPage,
    UserView,
)
from .authentication import Authentication
from .problems import problem_type, problems
from .schemas import LocalCredentials

Limit = Annotated[int, Query(ge=1, le=200)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]
View = TypeVar("View", UserView, GroupView)
Row = TypeVar("Row", User, Group)


def _check_password(password: str, minimum: int) -> None:
    """Refuse a new password below the configured minimum without echoing it."""
    if len(password) < minimum:
        raise RequestValidationError(
            [{"loc": ("body", "password"), "type": "string_too_short"}]
        )


def _page(
    rows: list[Row], limit: int, cursor: UUID | None
) -> tuple[list[Row], UUID | None]:
    start = 0
    if cursor is not None:
        try:
            start = next(i for i, row in enumerate(rows, 1) if row.id == cursor)
        except StopIteration:
            raise HTTPException(422) from None
    items = rows[start : start + limit]
    return items, items[-1].id if start + limit < len(rows) else None


def register_administration(
    app: FastAPI,
    engine: Engine,
    authentication: Authentication,
    clock: Callable[[], datetime],
    enabled_providers: frozenset[str],
    retention: timedelta,
    login: LocalLogin | None,
    password_min_length: int,
) -> None:
    """Register account, group and local membership operations."""
    current = authentication.current_user

    @contextmanager
    def transaction(response: Response) -> Iterator[Session]:
        response.headers["Cache-Control"] = "no-store"
        try:
            with Session(engine) as db, db.begin():
                yield db
        except PermissionError:
            raise HTTPException(403) from None
        except LookupError:
            raise HTTPException(404) from None
        except ValueError as error:
            name = str(error) or "idempotency_conflict"
            raise HTTPException(409, detail={"type": problem_type(name)}) from None

    def create(
        db: Session,
        actor_id: UUID,
        operation: str,
        key: UUID,
        name: str,
        model: type[View],
        execute: Callable[[datetime], User | Group],
        password: str | None = None,
    ) -> View:
        identity = (actor_id, operation, key)
        db.exec(
            select(func.pg_advisory_xact_lock(func.hashtext(f"command:{identity}")))
        )
        at = clock()
        digest = sha256(name.encode()).digest()
        previous = db.get(CommandReceipt, identity)
        if previous is not None and previous.expires_at > at:
            administration.require_admin(db, actor_id)
            if previous.fingerprint != digest:
                raise ValueError
            view = model.model_validate(previous.result)
            if password is not None:
                try:
                    credential = db.get_one(LocalCredential, view.id)
                    PasswordHasher().verify(credential.password_hash, password)
                except (NoResultFound, VerificationError):
                    raise ValueError from None
            return view
        view = model.model_validate(execute(at))
        db.merge(
            CommandReceipt(
                actor_id=actor_id,
                operation=operation,
                key=key,
                fingerprint=digest,
                result=view.model_dump(mode="json"),
                expires_at=at + retention,
            )
        )
        return view

    @app.post("/api/v1/users", status_code=201, responses=problems(401, 403, 409, 422))
    def create_user(
        body: LocalCredentials,
        key: Key,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> UserView:
        _check_password(body.password, password_min_length)
        with transaction(response) as db:
            return create(
                db,
                access.user_id,
                "create_user",
                key,
                body.username,
                UserView,
                lambda at: administration.create_local_user(
                    db, access.user_id, body.username, body.password, at=at
                ),
                password=body.password,
            )

    @app.post("/api/v1/groups", status_code=201, responses=problems(401, 403, 409, 422))
    def create_group(
        body: CreateGroup,
        key: Key,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> GroupView:
        with transaction(response) as db:
            return create(
                db,
                access.user_id,
                "create_group",
                key,
                body.name,
                GroupView,
                lambda at: administration.create_group(
                    db, access.user_id, body.name, at=at
                ),
            )

    @app.get("/api/v1/users", responses=problems(401, 403, 422))
    def users(
        response: Response,
        access: Annotated[Access, Depends(current)],
        limit: Limit = 50,
        cursor: UUID | None = None,
    ) -> UserPage:
        with transaction(response) as db:
            rows, following = _page(
                administration.list_users(db, access.user_id), limit, cursor
            )
            local = administration.local_login_ids(
                db, access.user_id, [row.id for row in rows]
            )
            groups: dict[UUID, list[MembershipRef]] = defaultdict(list)
            for membership, group, _ in administration.list_memberships(
                db, access.user_id
            ):
                groups[membership.user_id].append(
                    MembershipRef(
                        group_id=group.id, name=group.name, source=membership.source
                    )
                )
            return UserPage(
                items=[
                    UserEntry(
                        id=row.id,
                        display_name=row.display_name,
                        is_active=row.is_active,
                        groups=groups[row.id],
                        local_login=row.id in local,
                    )
                    for row in rows
                ],
                next_cursor=following,
            )

    @app.get("/api/v1/groups", responses=problems(401, 403, 422))
    def groups(
        response: Response,
        access: Annotated[Access, Depends(current)],
        limit: Limit = 50,
        cursor: UUID | None = None,
    ) -> GroupPage:
        with transaction(response) as db:
            rows, following = _page(
                administration.list_groups(db, access.user_id), limit, cursor
            )
            members: dict[UUID, list[MemberRef]] = defaultdict(list)
            for membership, group, user in administration.list_memberships(
                db, access.user_id
            ):
                members[group.id].append(
                    MemberRef(
                        user_id=user.id,
                        display_name=user.display_name,
                        is_active=user.is_active,
                        source=membership.source,
                    )
                )
            return GroupPage(
                items=[
                    GroupView(id=row.id, name=row.name, members=members[row.id])
                    for row in rows
                ],
                next_cursor=following,
            )

    @app.post(
        "/api/v1/users/{user_id}/deactivate",
        responses=problems(401, 403, 404, 409, 422),
    )
    def deactivate(
        user_id: UUID,
        body: DeactivateRequest,
        key: Key,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> MembershipResult:
        # Repeating the request changes nothing, so the key is checked but not replayed.
        with transaction(response) as db:
            return MembershipResult(
                changed=administration.deactivate_user(
                    db,
                    access.user_id,
                    user_id,
                    body.reason,
                    at=clock(),
                    enabled_providers=enabled_providers,
                )
            )

    @app.post(
        "/api/v1/users/{user_id}/reactivate",
        status_code=204,
        responses=problems(401, 403, 404, 409, 422),
    )
    def reactivate(
        user_id: UUID,
        key: Key,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> None:
        with transaction(response) as db:
            administration.reactivate_user(
                db,
                access.user_id,
                user_id,
                key=key,
                retention=retention,
                at=clock(),
            )

    @app.post(
        "/api/v1/users/{user_id}/display-name",
        status_code=204,
        responses=problems(401, 403, 404, 409, 422),
    )
    def set_display_name(
        user_id: UUID,
        body: DisplayNameChange,
        key: Key,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> None:
        with transaction(response) as db:
            administration.change_display_name(
                db,
                access.user_id,
                user_id,
                body.display_name,
                key=key,
                retention=retention,
                at=clock(),
            )

    if login is not None:

        @app.post(
            "/api/v1/users/{user_id}/password",
            status_code=204,
            responses=problems(401, 403, 404, 409, 422, 429),
        )
        def set_password(
            user_id: UUID,
            body: PasswordChange,
            key: Key,
            request: Request,
            response: Response,
            access: Annotated[Access, Depends(current)],
        ) -> None:
            _check_password(body.password, password_min_length)
            if request.client is None:
                raise HTTPException(400)
            with transaction(response) as db:
                refusal = administration.change_password(
                    db,
                    access.user_id,
                    user_id,
                    body.password,
                    current=body.current_password,
                    session_id=access.session_id,
                    login=login,
                    address=ip_address(request.client.host),
                    key=key,
                    retention=retention,
                    at=clock(),
                )
            if refusal is Refusal.limited:
                raise HTTPException(429)
            if refusal is not None:
                raise HTTPException(
                    403,
                    detail={"type": problem_type("current_password_incorrect")},
                )

    @app.delete(
        "/api/v1/groups/{group}",
        responses=problems(401, 403, 404, 409, 422),
    )
    def delete_group(
        group: GroupName,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> MembershipResult:
        with transaction(response) as db:
            administration.delete_group(db, access.user_id, group, at=clock())
        return MembershipResult(changed=True)

    @app.put(
        "/api/v1/users/{user_id}/local-groups/{group}",
        responses=problems(401, 403, 404, 409, 422),
    )
    def add(
        user_id: UUID,
        group: GroupName,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> MembershipResult:
        with transaction(response) as db:
            return MembershipResult(
                changed=administration.add_local_membership(
                    db, access.user_id, user_id, group, at=clock()
                )
            )

    @app.delete(
        "/api/v1/users/{user_id}/local-groups/{group}",
        responses=problems(401, 403, 404, 409, 422),
    )
    def remove(
        user_id: UUID,
        group: GroupName,
        response: Response,
        access: Annotated[Access, Depends(current)],
    ) -> MembershipResult:
        with transaction(response) as db:
            return MembershipResult(
                changed=administration.remove_local_membership(
                    db,
                    access.user_id,
                    user_id,
                    group,
                    at=clock(),
                    enabled_providers=enabled_providers,
                )
            )
