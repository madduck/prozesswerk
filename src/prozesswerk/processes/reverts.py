"""Decide what a revert undoes and who may ask for it (ADR-0038, ADR-0124).

A revert sets activations aside by marking them with its sequence number. How they
ended stays recorded, so undoing the revert only removes the mark. Execution and
replay share these functions and cannot drift.
"""

from collections.abc import Collection, Iterable, Sequence
from uuid import UUID

from ..db.runs import Activation, Event, Run, Task
from .bpmn import Document
from .graph import next_steps, steps_after, steps_in_order


def current(activations: Iterable[Activation]) -> dict[str, Activation]:
    """Return the activation that counts for each step that has one."""
    return {a.step_id: a for a in activations if a.reverted_seq is None}


def set_aside(
    activations: Iterable[Activation], tasks: Iterable[Task], steps: set[str], seq: int
) -> None:
    """Mark the current activations of these steps, and close their waiting tasks."""
    marked = {a.id for step, a in current(activations).items() if step in steps}
    for activation in activations:
        if activation.id in marked:
            activation.reverted_seq = seq
    for task in tasks:
        if task.activation_id in marked and task.status == "waiting":
            task.status = "cancelled"
            task.closed_seq = seq


def returning(
    activations: Iterable[Activation], tasks: Iterable[Task], seq: int
) -> list[Task]:
    """Return the tasks that wait again when the revert at ``seq`` is undone."""
    marked = {a.id for a in activations if a.reverted_seq == seq}
    return [t for t in tasks if t.activation_id in marked and t.closed_seq == seq]


def restore(
    activations: Iterable[Activation], tasks: Iterable[Task], seq: int
) -> list[Activation]:
    """Remove the mark of the revert at ``seq``, and let its tasks wait again.

    Returns the activations that count again.
    """
    for task in returning(activations, tasks, seq):
        task.status = "waiting"
        task.closed_seq = None
    restored = [a for a in activations if a.reverted_seq == seq]
    for activation in restored:
        activation.reverted_seq = None
    return restored


def undone_with(document: Document, step: str) -> set[str]:
    """Return a step and every step that follows from it."""
    return {step} | steps_after(document, step)


def undoes(
    document: Document, activations: Iterable[Activation], step: str
) -> list[str]:
    """Return the steps that sending a run back to ``step`` undoes, in order."""
    affected = steps_after(document, step) & current(activations).keys()
    order = [step.attrib["id"] for step in steps_in_order(document)]
    return [step for step in order if step in affected]


def latest(events: Iterable[Event]) -> Event | None:
    """Return the revert that can be undone, if any: the last one by a person.

    Takes the `RunReverted` and `RevertUndone` events of a run, in order.
    """
    pending: list[Event] = []
    for event in events:
        if event.type == "RunReverted":
            pending.append(event)
        else:
            pending.pop()
    # A blocked step would only send the run back again (ADR-0127).
    return pending[-1] if pending and "blocked" not in pending[-1].payload else None


def targets(
    document: Document,
    run: Run,
    activations: Sequence[Activation],
    tasks: Sequence[Task],
    user_id: UUID,
) -> dict[str, list[str]]:
    """Return the steps the user may send the run back to, and what each undoes.

    The starter may choose any finished step. Someone on an open step may choose
    one that leads to it. Whoever finished a step may take it back until a step
    directly after it is finished.
    """
    if run.status not in ("running", "completed"):
        return {}
    steps = current(activations)
    done = {step for step, a in steps.items() if a.status == "closed"}
    acting = {
        (task.activation_id, task.status) for task in tasks if task.actor_id == user_id
    }
    on = {
        step
        for step, a in steps.items()
        if step not in done and {(a.id, "waiting"), (a.id, "submitted")} & acting
    }
    allowed = {}
    for step in done:
        after = steps_after(document, step)
        if (
            user_id == run.starter_id
            or after & on
            or (
                (steps[step].id, "submitted") in acting
                and not next_steps(document, step) & done
            )
        ):
            allowed[step] = undoes(document, activations, step)
    return allowed


def discards(
    document: Document,
    revert: Event,
    activations: Iterable[Activation],
    tasks: Iterable[Task],
    handovers: Collection[int],
) -> list[str]:
    """Return the steps with work done since a revert, which undoing it sets aside.

    `handovers` has the events that gave a step to other people. Work that was lost
    like that since the revert counts too.
    """
    affected = undone_with(document, str(revert.payload["target"]))
    worked = {t.activation_id for t in tasks if t.status == "submitted"}
    steps = {
        a.step_id
        for a in activations
        if (
            a.reverted_seq is None
            or a.reverted_seq in handovers
            and a.reverted_seq > revert.seq
        )
        # Someone may close a vote before anyone has answered.
        and (a.id in worked or a.close_reason == "manual_close")
    }
    return [
        step.attrib["id"]
        for step in steps_in_order(document)
        if step.attrib["id"] in steps & affected
    ]
