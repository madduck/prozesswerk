"""Definition-time actor declarations, independent of activation membership."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal
from uuid import UUID

from sqlmodel import Session, select

from ..db.identity import Group, Identity
from .bpmn import BPMN, PW, Document


@dataclass(frozen=True)
class Participant:
    """A fixed reference, not a snapshot of the group’s members."""

    kind: Literal["person", "group"]
    ref: str
    provider: str | None = None


class UnknownParticipant(ValueError):
    """An unresolved declaration, identified by participant rather than identity."""

    def __init__(self, participant: str) -> None:
        super().__init__(f"unknown_participant:{participant}")
        self.participant = participant


def bind_participants(
    session: Session, participants: Mapping[str, Participant]
) -> dict[str, UUID]:
    """Resolve each declaration to a stable ID, leaving membership to activation.

    Raises:
        ValueError: A named person or group is unknown.
    """
    bindings = {}
    for name, participant in participants.items():
        if participant.kind == "person":
            target = session.exec(
                select(Identity.user_id).where(
                    Identity.provider == participant.provider,
                    Identity.subject == participant.ref,
                )
            ).one_or_none()
        else:
            target = session.exec(
                select(Group.id).where(Group.name == participant.ref)
            ).one_or_none()
        if target is None:
            raise UnknownParticipant(name)
        bindings[name] = target
    return bindings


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
