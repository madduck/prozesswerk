"""Definition-time actor declarations, independent of activation membership."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal
from uuid import UUID
from xml.etree.ElementTree import Element

from sqlmodel import Session, select

from ..db.identity import Group, Identity
from .bpmn import BPMN, PW, Document


@dataclass(frozen=True)
class Member:
    """A person named in a people list, identified as a person is."""

    subject: str
    provider: str


@dataclass(frozen=True)
class Participant:
    """A fixed reference, not a snapshot of the group’s members.

    A people list names its members instead of a group (ADR-0115).
    """

    kind: Literal["person", "group", "people"]
    ref: str | None = None
    provider: str | None = None
    members: tuple[Member, ...] = ()


class UnknownParticipant(ValueError):
    """An unresolved declaration, identified by participant rather than identity."""

    def __init__(self, participant: str) -> None:
        super().__init__(f"unknown_participant:{participant}")
        self.participant = participant


def _person(session: Session, provider: str | None, subject: str | None) -> UUID | None:
    return session.exec(
        select(Identity.user_id).where(
            Identity.provider == provider,
            Identity.subject == subject,
        )
    ).one_or_none()


def bind_participants(
    session: Session, participants: Mapping[str, Participant]
) -> dict[str, UUID | tuple[UUID, ...]]:
    """Resolve each declaration to stable IDs, leaving membership to activation.

    A people list resolves to the sorted IDs of its distinct users.

    Raises:
        ValueError: A named person, group or listed person is unknown.
    """
    bindings: dict[str, UUID | tuple[UUID, ...]] = {}
    for name, participant in participants.items():
        if participant.kind == "people":
            users = []
            for member in participant.members:
                user = _person(session, member.provider, member.subject)
                if user is None:
                    raise UnknownParticipant(name)
                users.append(user)
            bindings[name] = tuple(sorted(set(users)))
            continue
        if participant.kind == "person":
            target = _person(session, participant.provider, participant.ref)
        else:
            target = session.exec(
                select(Group.id).where(Group.name == participant.ref)
            ).one_or_none()
        if target is None:
            raise UnknownParticipant(name)
        bindings[name] = target
    return bindings


def _members(doc: Document, nodes: list[Element]) -> tuple[Member, ...]:
    """Read each member of a people list, refusing a repeated person and provider."""
    found: list[Member] = []
    for node in nodes:
        subject = node.get("person", "")
        provider = node.get("provider", "local")
        member = Member(subject, provider)
        if (
            not set(node.attrib) <= {"person", "provider"}
            or not subject.strip()
            or not provider.strip()
            or member in found
        ):
            raise doc.error("invalid_participant", node)
        found.append(member)
    return tuple(found)


def declared_participants(doc: Document) -> Mapping[str, Participant]:
    """Collect unique declarations and check each user task’s actor source.

    Raises:
        DefinitionError: A declaration or assignment violates ADR-0052.
    """
    participants: dict[str, Participant] = {}
    extension = f"{{{BPMN}}}extensionElements"
    actor = f"{{{PW}}}actor"
    declared = f"{extension}/{{{PW}}}participants/{{{PW}}}participant"
    for node in doc.process.findall(declared):
        name = node.get("name", "")
        members = node.findall(f"{{{PW}}}member")
        if members:
            if set(node.attrib) != {"name"} or not name.strip() or name in participants:
                raise doc.error("invalid_participant", node)
            participants[name] = Participant("people", members=_members(doc, members))
            continue
        kind: Literal["person", "group"] = (
            "person" if "person" in node.attrib else "group"
        )
        ref = node.get(kind, "")
        provider = node.get("provider", "local") if kind == "person" else None
        allowed = {"name", kind, "provider"} if kind == "person" else {"name", kind}
        if (
            not set(node.attrib) <= allowed
            or (provider is not None and not provider.strip())
            or not name.strip()
            or not ref.strip()
            or name in participants
        ):
            raise doc.error("invalid_participant", node)
        participants[name] = Participant(kind, ref, provider)
    for task in doc.process.findall(f"{{{BPMN}}}userTask"):
        assignments = task.findall(f"{extension}/{actor}")
        if len(assignments) != 1:
            raise doc.error("actor_count", task)
        assignment = assignments[0]
        source = assignment.get("source")
        if source == "participant":
            if (
                set(assignment.attrib) != {"source", "ref"}
                or assignment.get("ref") not in participants
            ):
                raise doc.error("undeclared_participant", assignment)
        elif source == "field":
            if set(assignment.attrib) != {"source", "step", "field"}:
                raise doc.error("invalid_actor_source", assignment)
        elif source not in ("starter", "previous") or set(assignment.attrib) != {
            "source"
        }:
            raise doc.error("invalid_actor_source", assignment)
    return MappingProxyType(participants)
