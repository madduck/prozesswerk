"""Rebuild checklist projections from pinned topology and recorded decisions."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from ..db.runs import Activation, Event, Run, RunAppointee, Task
from .bpmn import BPMN, PW, allows, completion_rule, parse_bpmn, required
from .deadlines import (
    next_strategy,
    opens_late,
    past_due,
    standing,
    strategies,
    wait_again,
)
from .director import replay
from .forms import date_defaults, task_forms
from .reverts import current, latest, restore, set_aside, undoes, undone_with
from .routes import sends_back, settle


def compare(
    xml: bytes,
    version: int,
    events: Sequence[Event],
    run: Run,
    activations: Sequence[Activation],
    tasks: Sequence[Task],
    appointees: Sequence[RunAppointee],
) -> list[str]:
    """Report divergent projections without reading live actors or form values."""
    document = parse_bpmn(xml)
    participants = {
        step.attrib["id"]: actor.attrib.get("ref")
        for step in document.process.findall(f"{{{BPMN}}}userTask")
        for actor in step.findall(f"{{{BPMN}}}extensionElements/{{{PW}}}actor")
    }
    forms = task_forms(document)
    problems: set[str] = set()
    opened: dict[UUID, Activation] = {}
    assigned: dict[UUID, Task] = {}
    completed: list[UUID] = []
    returns: list[Event] = []
    named: dict[UUID, int] = {}
    seq = 0
    name: str | None = None

    def skip_renames() -> None:
        # A rename changes no step or task, so it only moves the position (ADR-0102).
        nonlocal seq, name
        while seq >= 1 and seq < len(events) and events[seq].type == "RunRenamed":
            rename = events[seq]
            seq += 1
            if (
                rename.seq,
                rename.definition_id,
                rename.payload["schema_version"] == 1,
            ) != (seq, run.definition_id, True):
                raise ValueError
            name = str(rename.payload["name"])

    def appoint(event: Event) -> None:
        chosen = event.payload.get("named", {})
        if not isinstance(chosen, dict):
            raise TypeError
        for ids in chosen.values():
            for user in ids:
                named.setdefault(UUID(str(user)), event.seq)

    def at_end() -> bool:
        skip_renames()
        return seq == len(events)

    def take(kind: str, versions: tuple[int, ...] = (1,)) -> Event:
        nonlocal seq
        skip_renames()
        if seq >= len(events):
            raise ValueError
        event = events[seq]
        seq += 1
        if (
            event.seq,
            event.type,
            event.definition_id,
            event.payload["schema_version"] in versions,
        ) != (seq, kind, run.definition_id, True):
            raise ValueError
        return event

    try:
        first = take("RunStarted", (1, 2))
        if first.payload["version"] != version or first.actor_id is None:
            raise ValueError
        appoint(first)
        name = None if first.payload.get("name") is None else str(first.payload["name"])
        kickoff = first.payload.get("kickoff_ref")
        rebuilt = Run(
            id=run.id,
            definition_id=first.definition_id,
            starter_id=first.actor_id,
            status="running",
            started_at=first.recorded_at,
            head_seq=len(events),
            name=name,
            kickoff_ref=UUID(str(kickoff)) if kickoff else None,
        )
        cause = first
        parent = None
        fresh = False
        # What a step that was just handed over must look like.
        handed: dict[str, object] | None = None
        while True:
            skip_renames()
            counts = [opened[done] for done in completed]
            progress = replay(
                xml,
                [(a.step_id, str(a.outcome)) for a in counts if a.reverted_seq is None],
            )
            active = {
                a.step_id
                for a in opened.values()
                if a.status == "open" and a.reverted_seq is None
            }
            pending = set(progress.ready) - active
            new: dict[str, UUID] = {}
            waiting: set[tuple[UUID, UUID]] = set()
            for _ in range(len(pending)):
                event = take("StepActivated", (1, 2))
                p = event.payload
                source = (
                    p["actor_source"]
                    if event.payload["schema_version"] == 2
                    else "participant"
                )
                step = str(p["step"])
                pending.remove(step)
                aid = UUID(str(p["activation_id"]))
                new[step] = aid
                members = p["actors"]
                if (
                    not isinstance(members, list)
                    or not members
                    or aid in opened
                    or len(set(members)) != len(members)
                    or p["parent_activation_id"] != (str(parent) if parent else None)
                ):
                    raise ValueError
                _, expr = completion_rule(document, step)
                if (p["completion_expr"], p["completion_result"]) != (
                    expr,
                    required(expr, len(members)),
                ):
                    problems.add("completion")
                waiting.update((aid, UUID(member)) for member in members)
                closers = p.get("closers")
                if (closers is not None) != allows(document, step, "close"):
                    raise ValueError
                due = p.get("deadline_at")
                deadline = datetime.fromisoformat(str(due)) if due else None
                before, following = standing(document, step, opened.values())
                waits_for = (
                    None if p.get("escalation") is None else int(str(p["escalation"]))
                )
                opened[aid] = Activation(
                    id=aid,
                    run_id=run.id,
                    step_id=step,
                    actor_source=str(source),
                    # Older events do not name the participant.
                    participant=str(p.get("participant", participants[step]))
                    if source == "participant"
                    else None,
                    status="open",
                    completion_expr=str(p["completion_expr"]),
                    completion_result=int(str(p["completion_result"])),
                    activated_at=event.recorded_at,
                    date_defaults=date_defaults(
                        document, forms.get(step), event.recorded_at, deadline
                    ),
                    deadline_at=deadline,
                    escalation=waits_for,
                    opened_late=opens_late(waits_for, deadline, event.recorded_at),
                    closers=[UUID(c) for c in closers]
                    if isinstance(closers, list)
                    else None,
                    caused_by_seq=cause.seq,
                    parent_activation_id=parent,
                )
                expected = handed or {
                    "escalation": next_strategy(
                        document, step, following, deadline, event.recorded_at
                    ),
                    # A step that opens again stands as it did.
                    **(
                        before.model_dump(
                            include={"actor_source", "participant", "deadline_at"}
                        )
                        if before is not None
                        else {}
                    ),
                }
                if expected != opened[aid].model_dump(include=set(expected)):
                    raise ValueError
                handed = None
            if fresh:
                if cause.payload["successors"] != [str(new[s]) for s in sorted(new)]:
                    raise ValueError
                fresh = False
            while waiting:
                event = take("TaskCreated")
                p = event.payload
                tid = UUID(str(p["task_id"]))
                aid = UUID(str(p["activation_id"]))
                actor = UUID(str(p["actor"]))
                waiting.remove((aid, actor))
                if tid in assigned or p["step"] != opened[aid].step_id:
                    raise ValueError
                assigned[tid] = Task(
                    id=tid,
                    activation_id=aid,
                    actor_id=actor,
                    status="waiting",
                    created_seq=seq,
                )
            if progress.finished:
                rebuilt.status = "completed"
                end = take("RunCompleted")
                rebuilt.completed_at = end.recorded_at
                # Older events do not name the end points.
                if end.payload.get("ends", ends := list(progress.ends)) != ends:
                    raise ValueError
            if at_end():
                break
            if progress.finished and events[seq].type not in (
                "RunReverted",
                "RevertUndone",
                "RunArchived",
            ):
                raise ValueError
            if events[seq].type in ("RunCancelled", "RunArchived"):
                if not progress.finished:
                    take("RunCancelled")
                    rebuilt.status = "cancelled"
                    for task in assigned.values():
                        if task.status == "waiting":
                            task.status = "cancelled"
                            task.closed_seq = seq
                if not at_end():
                    take("RunArchived")
                    rebuilt.status = "archived"
                if not at_end():
                    raise ValueError
                break
            if events[seq].type in ("RunReverted", "RevertUndone"):
                cause = take(events[seq].type)
                parent = None
                last = cause if cause.type == "RunReverted" else latest(returns)
                if (
                    last is None
                    or "blocked" in cause.payload
                    or last is not cause
                    and cause.payload["reverted_seq"] != last.seq
                ):
                    raise ValueError
                steps = undone_with(document, str(last.payload["target"]))
                if last is cause:
                    counting = current(opened.values())
                    undone = cause.payload["undone"]
                    if (
                        counting[str(cause.payload["target"])].status != "closed"
                        or not isinstance(undone, list)
                        or {cause.payload["target"], *undone} != steps & set(counting)
                    ):
                        raise ValueError
                returns.append(cause)
                set_aside(
                    opened.values(),
                    assigned.values(),
                    steps,
                    cause.seq,
                )
                if last is not cause:
                    wait_again(
                        document,
                        restore(opened.values(), assigned.values(), last.seq),
                        cause.recorded_at,
                    )
                rebuilt.status = "running"
                rebuilt.completed_at = None
                continue
            late = None
            if events[seq].type == "EscalationFired":
                late = take("EscalationFired")
                p = late.payload
                activation = opened[UUID(str(p["activation_id"]))]
                position = p["position"]
                if (
                    not past_due(activation, late.recorded_at)
                    or activation.step_id != p["step"]
                    or activation.status != "open"
                    or activation.reverted_seq is not None
                ):
                    raise ValueError
                plan = strategies(document, activation.step_id)
                left = range(activation.escalation or 0, len(plan))
                if p["action"] == "none":
                    may_end = any(plan[index] is None for index in left)
                    if position is not None or may_end and not activation.opened_late:
                        raise ValueError
                    activation.escalation = None
                    continue
                if not isinstance(position, int) or position not in left:
                    raise ValueError
                strategy = plan[position]
                if (strategy is None) != (p["action"] == "end") or (
                    strategy is None and activation.opened_late
                ):
                    raise ValueError
                if strategy is not None:
                    set_aside(
                        [activation], assigned.values(), {activation.step_id}, seq
                    )
                    handed = {
                        "step_id": activation.step_id,
                        "actor_source": strategy.source,
                        "participant": strategy.participant,
                        "escalation": position + 1
                        if position + 1 < len(plan)
                        else None,
                    }
                    cause, parent = late, None
                    continue
                parent = activation.id
                data_ref = None
            by_hand = late is None and events[seq].type == "ActivationClosed"
            if late is not None:
                pass
            elif by_hand:
                # Someone closes a vote without a submission of their own.
                parent = UUID(str(events[seq].payload["activation_id"]))
                activation = opened[parent]
                data_ref = None
                if (
                    events[seq].actor_id not in (activation.closers or ())
                    or activation.status != "open"
                    or activation.reverted_seq is not None
                ):
                    raise ValueError
            else:
                event = take("TaskSubmitted", (1, 2))
                p = event.payload
                appoint(event)
                task = assigned[UUID(str(p["task_id"]))]
                parent = task.activation_id
                activation = opened[parent]
                # An administrator submits a proxy for the task's actor (ADR-0083).
                assignee = (
                    p["on_behalf_of"] if p["source"] == "proxy" else event.actor_id
                )
                if (
                    task.status != "waiting"
                    or past_due(activation, event.recorded_at)
                    or str(task.actor_id) != str(assignee)
                    or p["submitted_by"] != str(event.actor_id)
                ):
                    raise ValueError
                task.status = "submitted"
                task.submitted_by_id = event.actor_id
                task.submitted_seq = seq
                task.source = str(p["source"])
                task.choice = str(p["choice"])
                explained = task.source == "proxy" or task.choice != "count"
                reason = p.get("reason") if explained else None
                task.reason = None if reason is None else str(reason)
                task.data_ref = UUID(str(p["data_ref"])) if p["data_ref"] else None
                if (p["activation_id"], p["step"]) != (str(parent), activation.step_id):
                    raise ValueError
                data_ref = p["data_ref"]
            round_tasks = [o for o in assigned.values() if o.activation_id == parent]
            rule, expr = completion_rule(document, activation.step_id)
            result = (
                ("deadline", "expired")
                if late is not None
                else settle(
                    rule,
                    required(expr, len(round_tasks)) or 1,
                    round_tasks,
                    closing=None if activation.closers is None else by_hand,
                )
            )
            if result is None:
                continue
            close = take("ActivationClosed")
            if (close.payload["reason"], close.payload["outcome"]) != result:
                raise ValueError
            activation.status = "closed"
            activation.close_reason, activation.outcome = result
            activation.closed_at = close.recorded_at
            activation.count_total = sum(o.choice == "count" for o in round_tasks)
            for other in assigned.values():
                if other.activation_id == parent:
                    other.closed_seq = seq
                    if other.status == "waiting":
                        other.status = "cancelled"
            cause = take("StepCompleted")
            fresh = True
            if cause.payload["output"] != {
                "outcome": activation.outcome,
                "data_ref": data_ref,
            }:
                raise ValueError
            for item in (close, cause):
                if (item.payload["activation_id"], item.payload["step"]) != (
                    str(parent),
                    activation.step_id,
                ):
                    raise ValueError
            completed.append(activation.id)
            target = sends_back(document, activation.step_id, activation.outcome)
            if target is not None:
                cause = take("RunReverted")
                p = cause.payload
                blocked = p["blocked"]
                if not isinstance(blocked, dict):
                    raise TypeError
                # Older events name no outcome. It was always a block.
                if (p["target"], p["undone"], {"outcome": "veto", **blocked}) != (
                    target,
                    undoes(document, opened.values(), target),
                    {
                        "step": activation.step_id,
                        "activation_id": str(parent),
                        "outcome": activation.outcome,
                    },
                ):
                    raise ValueError
                returns.append(cause)
                set_aside(
                    opened.values(),
                    assigned.values(),
                    undone_with(document, target),
                    cause.seq,
                )
                parent = None
                fresh = False
    except (KeyError, ValueError, TypeError, AttributeError):
        return ["events"]
    rebuilt.name = name
    if rebuilt.model_dump() != run.model_dump():
        problems.add("run")
    if {a.id: a.model_dump() for a in activations} != {
        a.id: a.model_dump() for a in opened.values()
    }:
        problems.add("activations")
    if {t.id: t.model_dump() for t in tasks} != {
        t.id: t.model_dump() for t in assigned.values()
    }:
        problems.add("tasks")
    if {(p.user_id, p.first_seq) for p in appointees} != set(named.items()):
        problems.add("participants")
    return sorted(problems)
