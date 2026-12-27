"""Checklist projections, append-only events and separate form values."""

from datetime import datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlmodel import Field, SQLModel, col

RUN_EVENT_TYPES = (
    "RunStarted",
    "StepActivated",
    "TaskCreated",
    "TaskSubmitted",
    "ActivationClosed",
    "StepCompleted",
    "RunCompleted",
    "RunCancelled",
    "RunArchived",
    "RunRenamed",
    "RunReverted",
    "RevertUndone",
    "EscalationFired",
)
# The run events whose payload names a `step`.
STEP_EVENT_TYPES = (
    "StepActivated",
    "TaskCreated",
    "TaskSubmitted",
    "ActivationClosed",
    "StepCompleted",
    "EscalationFired",
)


class Run(SQLModel, table=True):
    """A checklist pinned to one deployed definition."""

    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'cancelled', 'archived')",
            name="run_status",
        ),
        sa.CheckConstraint(
            "status = 'archived' OR "
            "(status = 'completed') = (completed_at IS NOT NULL)",
            name="run_completion",
        ),
        sa.CheckConstraint("head_seq >= 0", name="run_head"),
        sa.CheckConstraint(
            "name IS NULL OR char_length(name) BETWEEN 1 AND 120", name="run_name"
        ),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    definition_id: UUID = Field(foreign_key="definition.id")
    starter_id: UUID = Field(foreign_key="user.id")
    name: str | None = Field(default=None, sa_type=sa.Text)
    status: str = Field(sa_type=sa.Text)
    head_seq: int
    started_at: datetime = Field(sa_type=sa.DateTime(timezone=True))
    completed_at: datetime | None = Field(
        default=None, sa_type=sa.DateTime(timezone=True)
    )
    kickoff_ref: UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid,
            sa.ForeignKey(
                "data_record.id", use_alter=True, name="run_kickoff_ref_fkey"
            ),
        ),
    )


class CommandReceipt(SQLModel, table=True):
    """The original run view for one actor’s retry key, without form data."""

    __tablename__ = "command_receipt"
    actor_id: UUID = Field(foreign_key="user.id", primary_key=True)
    operation: str = Field(sa_type=sa.Text, primary_key=True)
    key: UUID = Field(primary_key=True)
    fingerprint: bytes
    result: dict[str, object] = Field(sa_type=sa.JSON)
    expires_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


class Event(SQLModel, table=True):
    """One position in a run’s event log."""

    __table_args__ = (
        sa.CheckConstraint("seq > 0", name="event_seq"),
        sa.CheckConstraint(
            "type IN (" + ", ".join(f"'{name}'" for name in RUN_EVENT_TYPES) + ")",
            name="event_type",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(payload -> 'schema_version') IS NOT DISTINCT FROM 'number'",
            name="event_schema_version",
        ),
    )
    run_id: UUID = Field(foreign_key="run.id", primary_key=True)
    seq: int = Field(primary_key=True, sa_column_kwargs={"autoincrement": False})
    type: str = Field(sa_type=sa.Text)
    payload: dict[str, object] = Field(sa_type=JSONB)
    definition_id: UUID = Field(foreign_key="definition.id")
    actor_id: UUID | None = Field(default=None, foreign_key="user.id")
    session_id: UUID | None = None
    recorded_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


class DataRecord(SQLModel, table=True):
    """Form values referenced by ID from the audit trail."""

    __tablename__ = "data_record"
    __table_args__ = (
        sa.CheckConstraint(
            "kind IN ('form_submission', 'kickoff')", name="data_record_kind"
        ),
        sa.CheckConstraint(
            "schema_version > 0 AND created_seq > 0", name="data_record_version_seq"
        ),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    run_id: UUID = Field(foreign_key="run.id")
    kind: str = Field(sa_type=sa.Text)
    body: dict[str, object] = Field(sa_type=JSONB)
    schema_version: int
    created_seq: int
    created_at: datetime = Field(sa_type=sa.DateTime(timezone=True))


class RunAppointee(SQLModel, table=True):
    """A person picked in one of a run’s forms, who may see the run (ADR-0109)."""

    __tablename__ = "run_appointee"
    __table_args__ = (sa.CheckConstraint("first_seq > 0", name="run_appointee_seq"),)
    run_id: UUID = Field(foreign_key="run.id", primary_key=True)
    user_id: UUID = Field(foreign_key="user.id", primary_key=True)
    first_seq: int


class Activation(SQLModel, table=True):
    """One opening of a checklist step."""

    __table_args__ = (
        sa.CheckConstraint(
            "kind = 'user_task' AND actor_source IN ('participant', 'starter', 'field') "
            "AND (actor_source = 'participant') = (participant IS NOT NULL)",
            name="activation_kind_source",
        ),
        sa.CheckConstraint("status IN ('open', 'closed')", name="activation_status"),
        sa.CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND close_reason IS NULL AND outcome IS NULL) "
            "OR (status = 'closed' AND closed_at IS NOT NULL "
            "AND close_reason IS NOT NULL "
            "AND close_reason IN ('completion', 'quorum', 'answered', 'manual_close', "
            "'deadline') "
            "AND outcome IS NOT NULL AND outcome IN ('ok', 'veto', 'expired'))",
            name="activation_closure",
        ),
        sa.CheckConstraint(
            "completion_result >= 1 AND count_total >= 0", name="activation_counts"
        ),
        sa.Index(
            "activation_open_step",
            "run_id",
            "step_id",
            unique=True,
            postgresql_where=sa.text("status = 'open' AND reverted_seq IS NULL"),
        ),
        sa.CheckConstraint(
            "escalation IS NULL OR (escalation >= 0 AND deadline_at IS NOT NULL)",
            name="activation_escalation",
        ),
        sa.Index(
            "activation_escalations",
            "deadline_at",
            postgresql_where=sa.text(
                "status = 'open' AND reverted_seq IS NULL AND escalation IS NOT NULL"
            ),
        ),
        sa.Index(
            "activation_closers",
            "closers",
            postgresql_using="gin",
            postgresql_where=sa.text("closers IS NOT NULL"),
        ),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    run_id: UUID = Field(foreign_key="run.id")
    step_id: str = Field(sa_type=sa.Text)
    kind: str = Field(default="user_task", sa_type=sa.Text)
    parent_activation_id: UUID | None = Field(default=None, foreign_key="activation.id")
    caused_by_seq: int | None = None
    # The event that set it aside. Null for the one that counts (ADR-0124).
    reverted_seq: int | None = None
    status: str = Field(sa_type=sa.Text)
    close_reason: str | None = Field(default=None, sa_type=sa.Text)
    outcome: str | None = Field(default=None, sa_type=sa.Text)
    actor_source: str = Field(default="participant", sa_type=sa.Text)
    participant: str | None = Field(default=None, sa_type=sa.Text)
    completion_expr: str = Field(sa_type=sa.Text)
    completion_result: int
    count_total: int = 0
    # Who may close the vote, fixed when it opens. Null if it closes by itself.
    closers: list[UUID] | None = Field(default=None, sa_type=ARRAY(sa.Uuid))
    activated_at: datetime = Field(sa_type=sa.DateTime(timezone=True))
    date_defaults: dict[str, str] | None = Field(
        default=None, sa_type=JSONB(none_as_null=True)
    )
    closed_at: datetime | None = Field(default=None, sa_type=sa.DateTime(timezone=True))
    deadline_at: datetime | None = Field(
        default=None, sa_type=sa.DateTime(timezone=True)
    )
    # The position of the strategy that applies at the due date. Null if the date
    # only informs, or nothing is left to do (ADR-0131).
    escalation: int | None = None
    # Its time had passed when it opened, so it must not end by itself.
    opened_late: bool = Field(
        default=False, sa_column_kwargs={"server_default": sa.false()}
    )


class Task(SQLModel, table=True):
    """One actor’s assignment and optional submission."""

    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('waiting', 'submitted', 'cancelled')", name="task_status"
        ),
        sa.CheckConstraint(
            "(status = 'submitted' AND submitted_seq IS NOT NULL "
            "AND choice IS NOT NULL AND choice IN ('count', 'note', 'veto') "
            "AND ((source = 'self' AND submitted_by_id IS NOT DISTINCT FROM actor_id "
            "AND (choice = 'note' OR (reason IS NULL) = (choice = 'count'))) "
            "OR (source = 'proxy' AND submitted_by_id IS NOT NULL "
            "AND submitted_by_id <> actor_id AND reason IS NOT NULL))) "
            "OR (status <> 'submitted' AND submitted_seq IS NULL AND choice IS NULL "
            "AND source IS NULL AND submitted_by_id IS NULL AND data_ref IS NULL "
            "AND reason IS NULL)",
            name="task_submission",
        ),
        sa.Index(
            "task_live_actor",
            "activation_id",
            "actor_id",
            unique=True,
            postgresql_where=sa.text("status IN ('waiting', 'submitted')"),
        ),
        sa.Index("task_worklist", "actor_id", "status"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    activation_id: UUID = Field(foreign_key="activation.id")
    actor_id: UUID = Field(foreign_key="user.id")
    status: str = Field(sa_type=sa.Text)
    choice: str | None = Field(default=None, sa_type=sa.Text)
    source: str | None = Field(default=None, sa_type=sa.Text)
    submitted_by_id: UUID | None = Field(default=None, foreign_key="user.id")
    reason: str | None = Field(default=None, sa_type=sa.Text)
    data_ref: UUID | None = Field(default=None, foreign_key="data_record.id")
    submitted_seq: int | None = None
    created_seq: int
    closed_seq: int | None = None


def closes(user_id: UUID) -> sa.ColumnElement[bool]:
    """Match the votes that the user may close, or could have closed (ADR-0129)."""
    return sa.cast(col(Activation.closers), ARRAY(sa.Uuid)).contains([user_id])
