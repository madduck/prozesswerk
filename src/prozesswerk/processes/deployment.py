"""Deploy and read immutable checklist versions in the caller’s transaction."""

from datetime import datetime, timedelta
from hashlib import sha256
from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, tuple_
from sqlalchemy.orm import aliased
from sqlmodel import Session, col, select

from ..auth.administration import require_admin, require_definition_editor
from ..auth.sessions import RequestConflict
from ..db.audit import SystemEvent, SystemEventType
from ..db.definitions import (
    ArchivedProcess,
    Definition,
    DefinitionAsset,
    DefinitionDeclaredWebhook,
    DefinitionMember,
    DefinitionParticipant,
    DefinitionStartRule,
    DeploymentReceipt,
)
from ..db.notifications import usable_webhook
from ..schemas import DefinitionPage, DefinitionView
from .bpmn import BPMN, PW, parse_bpmn
from .bundle import add_files
from .checklist import Checklist, check_bundle
from .deadlines import handed_to
from .execution import startable
from .forms import date_defaults, start_form, time_zone, with_defaults
from .participants import bind_participants
from .queries import candidates

Base = UUID | Literal["none"] | None


class UnknownBase(Exception):
    """The base version of an edit does not exist."""


def _checked(db: Session, raw: bytes, base: Base) -> tuple[Checklist, str]:
    """Check a bundle and return it with its process name.

    Files other than the process come from the base version (ADR-0108).
    """
    previous = None
    if isinstance(base, UUID):
        previous = db.get(Definition, base)
        if previous is None:
            raise UnknownBase(base)
        files = db.exec(
            select(DefinitionAsset).where(
                DefinitionAsset.definition_id == base,
                DefinitionAsset.path != "process.bpmn",
            )
        )
        raw = add_files(raw, {file.path: file.content for file in files})
    checked = check_bundle(raw)
    process = checked.document.process
    name = process.get("name") or checked.key
    if previous is not None and previous.name != name:
        raise checked.document.error("process_renamed", process)
    return checked, name


def _latest(db: Session, name: str, base: Base) -> Definition | None:
    """Return the latest version, which must be the base if one is given."""
    latest = db.exec(
        select(Definition)
        .where(Definition.name == name)
        .order_by(col(Definition.version).desc())
        .limit(1)
    ).one_or_none()
    if base == "none" and latest is not None:
        raise RequestConflict("process_exists")
    if isinstance(base, UUID) and (latest is None or latest.id != base):
        raise RequestConflict("base_superseded")
    return latest


def _lock(db: Session) -> None:
    """Hold one lock for retry keys, versions per name and archived names."""
    db.exec(select(func.pg_advisory_xact_lock(func.hashtext("prozesswerk.deployment"))))


def _audit(
    db: Session, actor: UUID, at: datetime, event: SystemEventType, **payload: object
) -> None:
    db.add(SystemEvent(type=event, actor=str(actor), occurred_at=at, payload=payload))


def _with_unbound(
    db: Session, view: DefinitionView, checked: Checklist
) -> DefinitionView:
    """Name the declared webhooks that the definition cannot use (ADR-0112)."""
    view.unbound_webhooks = [
        webhook
        for webhook in checked.webhooks
        if usable_webhook(db, view.name, webhook) is None
    ]
    return view


def deploy(
    db: Session,
    actor: UUID,
    raw: bytes,
    key: UUID,
    at: datetime,
    retention: timedelta,
    base: Base = None,
) -> DefinitionView:
    """Make a checked bundle the latest version of its process.

    If the latest version already has this content, return it (ADR-0014). An
    archived process is restored (ADR-0128). `base` is the version the bundle was
    edited from, or `none` for a new process.

    Raises:
        PermissionError: The caller is not a designer or administrator.
        ValueError: The bundle or an actor binding is invalid.
        UnknownBase: The base version does not exist.
        RequestConflict: A live key refers to different content, or the base is
            not the latest version.
    """
    require_definition_editor(db, actor)
    checked, name = _checked(db, raw, base)
    process = checked.document.process
    bundle = checked.bundle
    _lock(db)
    receipt = db.get(DeploymentReceipt, (actor, key), populate_existing=True)
    if receipt is not None and receipt.expires_at > at:
        result = show(db, receipt.definition_id)
        if result.bundle_hash != bundle.digest:
            raise RequestConflict
        return _with_unbound(db, result, checked)

    row = latest = _latest(db, name, base)
    if row is None or row.bundle_hash != bundle.digest:
        bindings = bind_participants(db, checked.participants)
        row = Definition(
            name=name,
            version=latest.version + 1 if latest else 1,
            bundle_hash=bundle.digest,
            deployed_by=actor,
            deployed_at=at,
        )
        db.add(row)
        db.flush()
        rule = process.find(f"{{{BPMN}}}extensionElements/{{{PW}}}startRule")
        assert rule is not None
        db.add(
            DefinitionStartRule(
                definition_id=row.id, kind=rule.attrib["kind"], ref=rule.attrib["ref"]
            )
        )
        later = handed_to(checked.document)
        for participant, target in bindings.items():
            kind = checked.participants[participant].kind
            if isinstance(target, tuple):
                db.add(
                    DefinitionParticipant(
                        definition_id=row.id,
                        name=participant,
                        kind=kind,
                        on_escalation=participant in later,
                    )
                )
                db.flush()
                db.add_all(
                    DefinitionMember(
                        definition_id=row.id, name=participant, user_id=user
                    )
                    for user in target
                )
            else:
                db.add(
                    DefinitionParticipant(
                        definition_id=row.id,
                        name=participant,
                        kind=kind,
                        ref=target,
                        on_escalation=participant in later,
                    )
                )
        for webhook, events in checked.webhooks.items():
            db.add(
                DefinitionDeclaredWebhook(
                    definition_id=row.id, name=webhook, event_types=list(events)
                )
            )
        for path, content in bundle.files.items():
            db.add(
                DefinitionAsset(
                    definition_id=row.id,
                    path=path,
                    sha256=sha256(content).hexdigest(),
                    content=content,
                )
            )
        _audit(
            db,
            actor,
            at,
            SystemEventType.DefinitionDeployed,
            definition_id=str(row.id),
            name=name,
            version=row.version,
        )
    archived = db.get(ArchivedProcess, name)
    if archived is not None:
        db.delete(archived)
        _audit(db, actor, at, SystemEventType.ProcessRestored, name=name)

    if receipt is None:
        db.add(
            DeploymentReceipt(
                actor_id=actor, key=key, definition_id=row.id, expires_at=at + retention
            )
        )
    else:
        receipt.definition_id = row.id
        receipt.expires_at = at + retention
    db.flush()
    return _with_unbound(db, show(db, row.id), checked)


def archive(db: Session, actor: UUID, name: str, at: datetime) -> None:
    """Hide a process in all versions and refuse new runs of it (ADR-0128).

    Runs in progress continue. Archiving it again changes nothing.

    Raises:
        PermissionError: The caller is not an administrator.
        LookupError: No version of the process exists.
    """
    require_admin(db, actor)
    _lock(db)
    if _latest(db, name, None) is None:
        raise LookupError(name)
    if db.get(ArchivedProcess, name) is None:
        db.add(ArchivedProcess(name=name))
        _audit(db, actor, at, SystemEventType.ProcessArchived, name=name)


def validate(db: Session, actor: UUID, raw: bytes, base: Base = None) -> None:
    """Check a bundle as `deploy` does, and store nothing.

    Raises:
        PermissionError: The caller is not a designer or administrator.
        ValueError: The bundle or an actor binding is invalid.
        UnknownBase: The base version does not exist.
        RequestConflict: The base is not the latest version.
    """
    require_definition_editor(db, actor)
    checked, name = _checked(db, raw, base)
    _latest(db, name, base)
    bind_participants(db, checked.participants)


def _views(
    db: Session, rows: list[Definition], at: datetime | None
) -> list[DefinitionView]:
    anchors = {row.id: at or row.deployed_at for row in rows}
    ids = list(anchors)
    rules = {
        rule.definition_id: rule
        for rule in db.exec(
            select(DefinitionStartRule).where(
                col(DefinitionStartRule.definition_id).in_(ids)
            )
        )
    }
    participants: dict[UUID, dict[str, str]] = {key: {} for key in ids}
    for participant in db.exec(
        select(DefinitionParticipant).where(
            col(DefinitionParticipant.definition_id).in_(ids)
        )
    ):
        participants[participant.definition_id][participant.name] = participant.kind
    forms: dict[UUID, dict[str, object] | None] = {}
    icons: dict[UUID, str | None] = {}
    zones: dict[UUID, str | None] = {}
    for definition_id, content in db.exec(
        select(DefinitionAsset.definition_id, DefinitionAsset.content).where(
            col(DefinitionAsset.definition_id).in_(ids),
            DefinitionAsset.path == "process.bpmn",
        )
    ):
        doc = parse_bpmn(content)
        kickoff = start_form(doc)
        form = kickoff[1] if kickoff else None
        forms[definition_id] = with_defaults(
            form, date_defaults(doc, form, anchors[definition_id])
        )
        zones[definition_id] = time_zone(doc)
        icon = doc.process.find(f"{{{BPMN}}}extensionElements/{{{PW}}}icon")
        icons[definition_id] = icon.get("name") if icon is not None else None
    return [
        DefinitionView.model_validate(
            {
                **row.model_dump(),
                "start_kind": rules[row.id].kind,
                "start_ref": rules[row.id].ref,
                "participants": participants[row.id],
                "start_form": forms[row.id],
                "icon": icons[row.id],
                "time_zone": zones[row.id],
            }
        )
        for row in rows
    ]


def _archived() -> ColumnElement[bool]:
    return exists().where(col(ArchivedProcess.name) == col(Definition.name))


def _may_start(user_id: UUID) -> ColumnElement[bool]:
    """Match the latest version of each name that the user may start (ADR-0079)."""
    newer = aliased(Definition)
    latest = select(func.max(newer.version)).where(newer.name == Definition.name)
    return and_(
        startable(user_id),
        col(Definition.version) == latest.scalar_subquery(),
        ~_archived(),
    )


def page(
    db: Session,
    limit: int,
    cursor: UUID | None,
    startable_by: UUID | None = None,
    *,
    at: datetime | None = None,
    archived: bool = False,
) -> DefinitionPage:
    """List newest versions first, rejecting invalid limits and cursors.

    With `startable_by`, list only the latest version of each name that the
    user may start (ADR-0079), with the people its start form offers (ADR-0110).
    Archived processes are left out unless `archived` asks for only them (ADR-0128).
    """
    if not 1 <= limit <= 200:
        raise ValueError("invalid_limit")
    query = select(Definition).where(_archived() if archived else ~_archived())
    if startable_by is not None:
        query = query.where(_may_start(startable_by))
    if cursor is not None:
        previous = db.get(Definition, cursor)
        if previous is None:
            raise ValueError("invalid_cursor")
        query = query.where(
            tuple_(col(Definition.deployed_at), col(Definition.id))
            < (previous.deployed_at, previous.id)
        )
    query = query.order_by(
        col(Definition.deployed_at).desc(), col(Definition.id).desc()
    ).limit(limit + 1)
    rows = list(db.exec(query))
    views = _views(db, rows[:limit], at)
    if startable_by is not None:
        for view in views:
            view.candidates = candidates(db, view.id, view.start_form)
    return DefinitionPage(
        items=views,
        next_cursor=rows[limit - 1].id if len(rows) > limit else None,
    )


def bundle_files(
    db: Session, actor_id: UUID, definition_id: UUID
) -> list[DefinitionAsset]:
    """Return every stored file of one version, for its editors (ADR-0084).

    Raises:
        PermissionError: The actor is not a designer or administrator.
        LookupError: The version does not exist.
    """
    require_definition_editor(db, actor_id)
    if db.get(Definition, definition_id) is None:
        raise LookupError(definition_id)
    return list(
        db.exec(
            select(DefinitionAsset)
            .where(DefinitionAsset.definition_id == definition_id)
            .order_by(col(DefinitionAsset.path))
        )
    )


def process_xml(db: Session, definition_id: UUID) -> bytes:
    """Return the deployed `process.bpmn` of one version for any reader (ADR-0137).

    Raises:
        LookupError: The version does not exist.
    """
    if db.get(Definition, definition_id) is None:
        raise LookupError(definition_id)
    return db.exec(
        select(DefinitionAsset.content).where(
            DefinitionAsset.definition_id == definition_id,
            DefinitionAsset.path == "process.bpmn",
        )
    ).one()


def show(
    db: Session,
    definition_id: UUID,
    reader: UUID | None = None,
    *,
    at: datetime | None = None,
) -> DefinitionView:
    """Return one immutable version or raise LookupError if it does not exist.

    If `reader` may start it, include the people its start form offers (ADR-0110).
    """
    row = db.get(Definition, definition_id)
    if row is None:
        raise LookupError(definition_id)
    (view,) = _views(db, [row], at)
    if reader is not None:
        admitted = select(Definition.id).where(
            Definition.id == definition_id, _may_start(reader)
        )
        if db.exec(admitted).first() is not None:
            view.candidates = candidates(db, view.id, view.start_form)
    return view
