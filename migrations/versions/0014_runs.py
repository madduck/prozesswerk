"""Store checklist runs, assignments, events and separate form values."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0014"
down_revision = "0013"


def upgrade() -> None:
    """Keep the event log append-only and form values out of runtime reads."""
    op.create_table(
        "run",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "definition_id", sa.Uuid, sa.ForeignKey("definition.id"), nullable=False
        ),
        sa.Column("starter_id", sa.Uuid, sa.ForeignKey("user.id"), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("head_seq", sa.Integer, nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('running', 'completed')", name="run_status"),
        sa.CheckConstraint(
            "(status = 'completed') = (completed_at IS NOT NULL)", name="run_completion"
        ),
        sa.CheckConstraint("head_seq >= 0", name="run_head"),
    )
    op.create_table(
        "event",
        sa.Column("run_id", sa.Uuid, sa.ForeignKey("run.id"), primary_key=True),
        sa.Column("seq", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column(
            "definition_id", sa.Uuid, sa.ForeignKey("definition.id"), nullable=False
        ),
        sa.Column("actor_id", sa.Uuid, sa.ForeignKey("user.id")),
        sa.Column("session_id", sa.Uuid),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("seq > 0", name="event_seq"),
        sa.CheckConstraint(
            "type IN ('RunStarted', 'StepActivated', 'TaskSubmitted', 'ActivationClosed', 'StepCompleted', 'RunCompleted')",
            name="event_type",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(payload -> 'schema_version') IS NOT DISTINCT FROM 'number'",
            name="event_schema_version",
        ),
    )
    op.create_table(
        "data_record",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("run_id", sa.Uuid, sa.ForeignKey("run.id"), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("body", JSONB, nullable=False),
        sa.Column("schema_version", sa.Integer, nullable=False),
        sa.Column("created_seq", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind = 'form_submission'", name="data_record_kind"),
        sa.CheckConstraint(
            "schema_version > 0 AND created_seq > 0", name="data_record_version_seq"
        ),
    )
    op.create_table(
        "activation",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("run_id", sa.Uuid, sa.ForeignKey("run.id"), nullable=False),
        sa.Column("step_id", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("parent_activation_id", sa.Uuid, sa.ForeignKey("activation.id")),
        sa.Column("caused_by_seq", sa.Integer),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("close_reason", sa.Text),
        sa.Column("outcome", sa.Text),
        sa.Column("actor_source", sa.Text, nullable=False),
        sa.Column("actor_slot", sa.Text, nullable=False),
        sa.Column("completion_expr", sa.Text, nullable=False),
        sa.Column("completion_result", sa.Integer, nullable=False),
        sa.Column("count_total", sa.Integer, nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "kind = 'user_task' AND actor_source = 'slot'",
            name="activation_kind_source",
        ),
        sa.CheckConstraint("status IN ('open', 'closed')", name="activation_status"),
        sa.CheckConstraint(
            "(status = 'open' AND closed_at IS NULL AND close_reason IS NULL AND outcome IS NULL) "
            "OR (status = 'closed' AND closed_at IS NOT NULL "
            "AND close_reason IS NOT DISTINCT FROM 'completion' AND outcome IS NOT DISTINCT FROM 'ok')",
            name="activation_closure",
        ),
        sa.CheckConstraint(
            "completion_result >= 1 AND count_total >= 0", name="activation_counts"
        ),
    )
    op.create_index(
        "activation_open_step",
        "activation",
        ["run_id", "step_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_table(
        "task",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column(
            "activation_id", sa.Uuid, sa.ForeignKey("activation.id"), nullable=False
        ),
        sa.Column("actor_id", sa.Uuid, sa.ForeignKey("user.id"), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("choice", sa.Text),
        sa.Column("source", sa.Text),
        sa.Column("submitted_by_id", sa.Uuid, sa.ForeignKey("user.id")),
        sa.Column("data_ref", sa.Uuid, sa.ForeignKey("data_record.id")),
        sa.Column("submitted_seq", sa.Integer),
        sa.Column("created_seq", sa.Integer, nullable=False),
        sa.Column("closed_seq", sa.Integer),
        sa.CheckConstraint(
            "status IN ('waiting', 'submitted', 'cancelled')", name="task_status"
        ),
        sa.CheckConstraint(
            "(status = 'submitted' AND submitted_seq IS NOT NULL "
            "AND choice IS NOT DISTINCT FROM 'count' AND source IS NOT DISTINCT FROM 'self' "
            "AND submitted_by_id IS NOT DISTINCT FROM actor_id) "
            "OR (status <> 'submitted' AND submitted_seq IS NULL AND choice IS NULL "
            "AND source IS NULL AND submitted_by_id IS NULL AND data_ref IS NULL)",
            name="task_submission",
        ),
    )
    op.create_index(
        "task_live_actor",
        "task",
        ["activation_id", "actor_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('waiting', 'submitted')"),
    )
    op.create_index("task_worklist", "task", ["actor_id", "status"])
    op.execute("GRANT SELECT, INSERT ON run, event TO prozesswerk_app")
    op.execute(
        "GRANT UPDATE (status, head_seq, completed_at) ON run TO prozesswerk_app"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON activation, task TO prozesswerk_app")
    op.execute("GRANT INSERT ON data_record TO prozesswerk_app")
    op.execute("GRANT SELECT ON data_record TO prozesswerk_data")


def downgrade() -> None:
    """Refuse to erase run history, including concurrent starts."""
    op.execute("LOCK TABLE run IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM run) THEN
                RAISE EXCEPTION 'Cannot drop stored runs';
            END IF;
        END $$
    """)
    op.drop_table("task")
    op.drop_table("activation")
    op.drop_table("data_record")
    op.drop_table("event")
    op.drop_table("run")
