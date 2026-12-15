"""Definition-time actor declarations, independent of activation membership."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from .bpmn import BPMN, PW, Document


@dataclass(frozen=True)
class Slot:
    """A fixed reference, not a snapshot of the group’s members."""

    kind: Literal["person", "group"]
    ref: str


def actor_slots(doc: Document) -> Mapping[str, Slot]:
    """Collect unique declarations and check each user task’s actor source.

    Raises:
        DefinitionError: A declaration or assignment violates ADR-0052.
    """
    slots: dict[str, Slot] = {}
    extension = f"{{{BPMN}}}extensionElements"
    actor = f"{{{PW}}}actor"
    for node in doc.process.findall(f"{extension}/{{{PW}}}actors/{actor}"):
        name = node.get("name", "")
        kind: Literal["person", "group"] = (
            "person" if "person" in node.attrib else "group"
        )
        ref = node.get(kind, "")
        if (
            set(node.attrib) != {"name", kind}
            or not name.strip()
            or not ref.strip()
            or name in slots
        ):
            raise doc.error("invalid_actor_slot", node)
        slots[name] = Slot(kind, ref)
    for task in doc.process.findall(f"{{{BPMN}}}userTask"):
        assignments = task.findall(f"{extension}/{actor}")
        if len(assignments) != 1:
            raise doc.error("actor_count", task)
        assignment = assignments[0]
        source = assignment.get("source")
        if source == "slot":
            if (
                set(assignment.attrib) != {"source", "ref"}
                or assignment.get("ref") not in slots
            ):
                raise doc.error("undeclared_actor_slot", assignment)
        elif source not in ("starter", "previous") or set(assignment.attrib) != {
            "source"
        }:
            raise doc.error("invalid_actor_source", assignment)
    return MappingProxyType(slots)
