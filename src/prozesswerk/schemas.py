"""Wire models shared by the API and command-line client."""

import json
import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    field_validator,
    model_validator,
)

from .auth.fields import StoredText
from .config.auth import PASSWORD_MAX_LENGTH
from .config.oidc import Endpoint

StartKind = Literal["any_authenticated", "group", "people", "person"]


def _storable(data: dict[str, object]) -> dict[str, object]:
    """Reject values that Python parses from JSON but JSONB cannot hold.

    These are NaN, infinity, unpaired surrogates and NUL, at any depth.
    """
    json.dumps(data, allow_nan=False, ensure_ascii=False).encode()
    pending: list[object] = [data]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
        elif isinstance(item, str) and "\x00" in item:
            raise ValueError("nul_in_text")
    return data


StoredData = Annotated[dict[str, object], AfterValidator(_storable)]


class Deliverables(BaseModel):
    """Visible submission fields by step, or null for a redacted record."""

    steps: dict[str, dict[str, object] | None]
    # The label of each step in ``steps``, or null if the definition sets none.
    names: dict[str, str | None]
    # The form's title of each field in ``steps`` that has one.
    labels: dict[str, dict[str, str]]
    # The fields of each step in ``steps`` that hold a checked link (ADR-0082).
    links: dict[str, list[str]]
    head_seq: int


class DefinitionProblem(BaseModel):
    """Public diagnostic fields for a rejected definition."""

    type: str
    path: str | None
    element: str | None = None
    element_id: str | None = None
    line: int | None = None
    column: int | None = None
    participant: str | None = None


class Person(BaseModel):
    """A user shown to other participants by name only."""

    id: UUID
    display_name: str


class DefinitionView(BaseModel):
    """One immutable version, its start rule and declared actor kinds."""

    id: UUID
    name: str
    version: int
    bundle_hash: str
    start_kind: StartKind
    start_ref: str | None
    participants: dict[str, str]
    start_form: dict[str, object] | None
    # The Lucide name the process declares, or null (ADR-0121).
    icon: str | None
    # The IANA zone of every time in its forms, or null (ADR-0130).
    time_zone: str | None
    # Filled only for a caller who may start this version (ADR-0110).
    candidates: dict[str, list[Person]] = Field(default_factory=dict)
    # Declared webhooks it cannot use. Only the answer to a deployment has them.
    unbound_webhooks: list[str] | None = None


class DefinitionPage(BaseModel):
    """A page of deployed versions, newest first."""

    items: list[DefinitionView]
    next_cursor: UUID | None


class ArchiveProcess(BaseModel):
    """Name the process to archive, in all its versions (ADR-0128)."""

    model_config = ConfigDict(extra="forbid")
    name: StoredText


class StartRun(BaseModel):
    """Start a checklist pinned to one version, with optional kickoff data."""

    model_config = ConfigDict(extra="forbid")
    definition_id: UUID
    kickoff: StoredData = Field(default_factory=dict)
    name: StoredText | None = Field(
        default=None, min_length=1, max_length=120, pattern=r"\S"
    )


class Vote(StrEnum):
    """What a submission says: done or approved, an abstention, or a block."""

    COUNT = "count"
    NOTE = "note"
    VETO = "veto"


class Submission(BaseModel):
    """Submit form values against the run revision the actor saw.

    An administrator sends a ``reason`` to record a proxy submission for the
    assigned person (ADR-0083). A block (``veto``) always needs a ``reason``, and
    an abstention (``note``) may have one. Neither carries form values (ADR-0129).
    """

    model_config = ConfigDict(extra="forbid")
    head_seq: int = Field(strict=True, ge=1)
    choice: Vote = Vote.COUNT
    data: StoredData = Field(default_factory=dict)
    reason: StoredText | None = Field(
        default=None, min_length=1, max_length=1024, pattern=r"\S"
    )


class RenameRun(BaseModel):
    """A new name for a run, given by its starter (ADR-0102)."""

    model_config = ConfigDict(extra="forbid")
    name: StoredText = Field(min_length=1, max_length=120, pattern=r"\S")


class CancelRun(BaseModel):
    """An administrator’s reason for stopping a running checklist (ADR-0087)."""

    model_config = ConfigDict(extra="forbid")
    reason: StoredText = Field(min_length=1, max_length=1024, pattern=r"\S")


class RevertRun(BaseModel):
    """Send a run back to a finished step (ADR-0038)."""

    model_config = ConfigDict(extra="forbid")
    target_step: StoredText = Field(min_length=1, max_length=255)
    reason: StoredText = Field(min_length=1, max_length=1024, pattern=r"\S")
    head_seq: int = Field(strict=True, ge=1)


class UndoRevert(BaseModel):
    """Undo the latest revert. A reason is needed if that sets work aside."""

    model_config = ConfigDict(extra="forbid")
    head_seq: int = Field(strict=True, ge=1)
    reason: StoredText | None = Field(
        default=None, min_length=1, max_length=1024, pattern=r"\S"
    )


class ReplayReport(BaseModel):
    """Event count and divergent parts of a checklist run."""

    run_id: UUID
    head_seq: int
    mismatches: list[str]


class ActiveStep(BaseModel):
    """An open step and the actors it still waits on."""

    id: str
    name: str | None
    deadline_at: AwareDatetime | None = None
    waiting_on: list[Person]


class RunStatus(StrEnum):
    """States to filter runs by. Archived runs are listed apart (ADR-0087)."""

    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class RunView(BaseModel):
    """Current progress of one checklist."""

    id: UUID
    definition_id: UUID
    starter_id: UUID
    name: str | None = None
    status: str
    head_seq: int
    started_at: AwareDatetime
    completed_at: AwareDatetime | None
    active_steps: list[ActiveStep]
    # The names of the end points that a completed run reached (ADR-0127).
    results: list[str] = Field(default_factory=list)


class Contributor(Person):
    """Someone whose part of a step is done, by themselves or on their behalf."""

    # An administrator recorded it for them (ADR-0083).
    proxy: bool
    # How they voted, and why they did not approve. Null unless the reader may know
    # (ADR-0127).
    choice: Vote | None
    reason: str | None


class Tally(BaseModel):
    """How a vote stands. Only the people who may know the votes get it."""

    needed: int
    approvals: int
    blocks: int
    abstentions: int
    waiting: int


class ActivationView(BaseModel):
    """One opening of a step, with the people on it and no submitted values."""

    id: UUID
    step_id: str
    step_name: str | None
    # ``stopped``: the run was cancelled while the step was open. ``reverted``: a
    # revert or its undoing set this opening aside, so it no longer counts.
    # ``handed_over``: other people got the step when its due date passed.
    status: Literal["open", "done", "stopped", "reverted", "handed_over"]
    activated_at: AwareDatetime
    closed_at: AwareDatetime | None
    deadline_at: AwareDatetime | None
    # What happens when the due date passes: other people get the step, or it ends.
    # Null if nothing does (ADR-0131).
    next_escalation: Literal["assign", "end"] | None
    # The step ended without approval or unfinished, because its time ran out.
    out_of_time: bool
    waiting_on: list[Person]
    done_by: list[Contributor]
    # Set for a vote, if the reader may know how people voted (ADR-0129).
    tally: Tally | None
    # The caller may close this vote now.
    can_close: bool
    # Set if the caller may send the run back to this step: the steps that this
    # would undo as well.
    undoes: list[str] | None


class StepRef(BaseModel):
    """A step of the definition that the run has not reached."""

    id: str
    name: str | None
    # False if it depends on how an earlier step ends.
    certain: bool


class Answer(BaseModel):
    """Someone who did not approve a step. An abstention may have no reason."""

    by: Person
    choice: Vote
    reason: str | None


class Unapproved(BaseModel):
    """An earlier step that was not approved, for the people who now act on it."""

    step_id: str
    step_name: str | None
    # ``veto``: someone blocked it. ``expired``: it got too few approvals.
    # ``deadline``: its time ran out.
    outcome: Literal["veto", "expired", "deadline"]
    answers: list[Answer]


class Returned(BaseModel):
    """Who sent a run back, when and why. Not everyone may read the reason."""

    by: Person
    at: AwareDatetime
    reason: str | None


class RevertView(BaseModel):
    """One revert of a run, and whether the caller can undo it (ADR-0124).

    If a step that was not approved sent the run back, nobody did: ``by`` is null, and
    that step is named with its outcome (ADR-0127).
    """

    by: Person | None
    at: AwareDatetime
    reason: str | None
    blocked_step_id: str | None
    blocked_step_name: str | None
    blocked_outcome: Literal["veto", "expired", "deadline"] | None
    step_id: str
    step_name: str | None
    undone_by: Person | None
    can_undo: bool
    # The steps with work done since, which undoing the revert would set aside.
    discards: list[str]


class RunProgress(BaseModel):
    """Every step of a run that has opened, oldest first, and those to come."""

    items: list[ActivationView]
    upcoming: list[StepRef]
    reverts: list[RevertView]
    head_seq: int


class RunNotice(BaseModel):
    """A run changed; fetch it again if ``head_seq`` is newer than yours."""

    run_id: UUID
    head_seq: int


class RunPage(BaseModel):
    """A page of visible runs."""

    items: list[RunView]
    next_cursor: str | None


class InputRef(BaseModel):
    """A field of an earlier step or the start form that a waiting task may read."""

    step: str
    field: str


class TaskView(BaseModel):
    """An assigned task and the schema for its input, if any."""

    id: UUID
    run_id: UUID
    activation_id: UUID
    step_id: str
    step_name: str | None
    action_label: str | None
    done_label: str | None
    status: str
    deadline_at: AwareDatetime | None
    # What happens when the due date passes: other people get the step, or it ends.
    # The task takes no answers from then on. Null if nothing happens (ADR-0131).
    next_escalation: Literal["assign", "end"] | None
    # The actor got the step because others did not finish it in time.
    handed_over: bool
    head_seq: int
    form: dict[str, object] | None
    # The IANA zone of every time in the form, or null (ADR-0130).
    time_zone: str | None
    inputs: list[InputRef]
    # Set if a revert opened this step again.
    returned: "Returned | None" = None
    # Set if the step opened because an earlier one was not approved.
    unapproved: Unapproved | None = None
    # The actor may block the step, or abstain, instead of submitting it.
    can_block: bool
    can_abstain: bool
    # The caller's own earlier answers, to start from. Only when showing one task.
    previous: dict[str, object] | None = None
    # Only for the assigned person and administrators (ADR-0092).
    candidates: dict[str, list[Person]] = Field(default_factory=dict)


class TaskPage(BaseModel):
    """A page of the caller’s waiting tasks, soonest deadline first."""

    items: list[TaskView]
    next_cursor: str | None


class CloseVote(BaseModel):
    """Close a vote against the run revision that the caller saw (ADR-0129)."""

    model_config = ConfigDict(extra="forbid")
    head_seq: int = Field(strict=True, ge=1)


class OpenVote(BaseModel):
    """An open vote that the caller may close, and how it stands."""

    activation_id: UUID
    run_id: UUID
    head_seq: int
    step_id: str
    step_name: str | None
    activated_at: AwareDatetime
    deadline_at: AwareDatetime | None
    # `end`: it closes by itself then. Null if the date only informs (ADR-0132).
    next_escalation: Literal["assign", "end"] | None
    tally: Tally


class OpenVotePage(BaseModel):
    """A page of votes that the caller may close, oldest first."""

    items: list[OpenVote]
    next_cursor: str | None


class RunTaskView(TaskView):
    """An open task in a run, with the person it is assigned to (oversight only)."""

    actor: Person


class RunTaskList(BaseModel):
    """One page of the open tasks in a run, for an administrator or auditor."""

    items: list[RunTaskView]
    next_cursor: str | None


class EventView(BaseModel):
    """One event with references rather than submitted form values."""

    model_config = ConfigDict(from_attributes=True)
    run_id: UUID
    seq: int
    type: str
    payload: dict[str, object]
    definition_id: UUID
    definition_version: int
    actor_id: UUID | None
    session_id: UUID | None
    recorded_at: AwareDatetime


class EventPage(BaseModel):
    """Events in sequence order and the next after_seq value, if any."""

    items: list[EventView]
    next_seq: int | None


class AuditEntry(BaseModel):
    """One privileged action outside a process run."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    type: str
    actor: str
    occurred_at: AwareDatetime
    payload: dict[str, object]
    schema_version: int

    @field_validator("occurred_at")
    @classmethod
    def as_utc(cls, value: datetime) -> datetime:
        """Keep the wire time independent of the database session time zone."""
        return value.astimezone(UTC)


class SystemEvents(BaseModel):
    """A page of privileged actions and the cursor for the next page."""

    items: list[AuditEntry]
    next_cursor: UUID | None


class DevicePoll(BaseModel):
    """An engine-only handle, not the upstream device code."""

    ticket: str = Field(min_length=43, max_length=43, repr=False)


class Pending(BaseModel):
    """Seconds to wait before the next request."""

    interval: int = Field(gt=0)


class DeviceStart(DevicePoll, Pending):
    """Instructions to display and the private polling ticket."""

    verification_uri: Endpoint
    verification_uri_complete: Endpoint | None = None
    user_code: str = Field(pattern=r"^[ -~]+$", max_length=128)
    expires_in: int = Field(gt=0)


class LocalCredentials(BaseModel):
    """Local login request, excluded from diagnostic representations."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    username: StoredText = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH, repr=False)


class RefreshRequest(BaseModel):
    """Present only an engine refresh token."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    refresh_token: str = Field(min_length=1, max_length=256, repr=False)


class TokenPair(RefreshRequest):
    """Credentials issued together after a successful transaction."""

    access_token: str = Field(repr=False)


class RevokeRequest(BaseModel):
    """Administrator-supplied reason for ending a user’s sessions."""

    reason: StoredText = Field(min_length=1, max_length=1024, pattern=r"\S")


class RevokeResult(BaseModel):
    """Number of sessions closed by the original request."""

    revoked: int


# Headers that the engine sets, or that control the connection or the body.
_RESERVED_HEADERS = {
    "accept",
    "accept-encoding",
    "authorization",
    "connection",
    "expect",
    "host",
    "keep-alive",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "user-agent",
}
_RESERVED_PREFIXES = ("content-", "proxy-", "webhook-")
WebhookName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")]


class WebhookParameter(BaseModel):
    """A header or query parameter. A secret without a value keeps the stored one."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    value: str | None = Field(default=None, min_length=1, max_length=4096, repr=False)
    secret: bool = False

    @model_validator(mode="after")
    def check_value(self) -> Self:
        """Require a plain value, and refuse control characters."""
        if self.value is None and not self.secret:
            raise ValueError("value_required")
        if not (self.name + (self.value or "")).isprintable():
            raise ValueError("control_character")
        return self


class WebhookBearer(BaseModel):
    """A bearer token. Without a value, the stored token stays."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    value: str | None = Field(
        default=None, max_length=4096, pattern=r"^[\x21-\x7e]+$", repr=False
    )


class WebhookChange(BaseModel):
    """Every setting of a webhook. An omitted setting is cleared (ADR-0112)."""

    model_config = ConfigDict(hide_input_in_errors=True, extra="forbid")
    description: StoredText = Field(default="", max_length=500)
    url: str = Field(max_length=2048)
    # The only definition that may use the webhook, or null for all of them.
    process: StoredText | None = None
    bearer: WebhookBearer | None = None
    headers: list[WebhookParameter] = Field(default_factory=list, max_length=20)
    query: list[WebhookParameter] = Field(default_factory=list, max_length=20)

    @field_validator("url")
    @classmethod
    def check_url(cls, url: str) -> str:
        """Require HTTPS without credentials, a fragment or whitespace."""
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.port == 0  # Reading an invalid port raises ValueError.
            or parts.username is not None
            or parts.password is not None
            or "#" in url
            or any(c.isspace() or not c.isprintable() for c in url)
        ):
            raise ValueError("invalid_webhook_url")
        return url

    @field_validator("headers")
    @classmethod
    def check_headers(cls, headers: list[WebhookParameter]) -> list[WebhookParameter]:
        """Require valid, unreserved headers, and store their names in lower case."""
        for header in headers:
            header.name = header.name.lower()
            value = header.value or ""
            if (
                re.fullmatch(r"[a-z0-9!#$%&'*+.^_`|~-]+", header.name) is None
                or header.name in _RESERVED_HEADERS
                or header.name.startswith(_RESERVED_PREFIXES)
                or not value.isascii()
                or value != value.strip()
            ):
                raise ValueError("invalid_header")
        return headers

    @field_validator("headers", "query")
    @classmethod
    def check_unique(cls, items: list[WebhookParameter]) -> list[WebhookParameter]:
        """Refuse a name that appears twice."""
        if len({item.name for item in items}) != len(items):
            raise ValueError("duplicate_name")
        return items


class WebhookView(WebhookChange):
    """A webhook without its secret values, and the definitions that use it."""

    name: WebhookName
    used_by: list[str]


class WebhookResult(WebhookView):
    """A saved webhook. The signing secret is present only on creation."""

    secret: str | None = Field(default=None, repr=False)


class WebhookList(BaseModel):
    """One page of the deployment's webhooks, by name."""

    items: list[WebhookView]
    next_cursor: str | None


class WebhookDeclaration(BaseModel):
    """A webhook name that a definition declares, and whether it may use one."""

    process: str
    name: str
    events: list[str]
    status: Literal["bound", "unbound"]


class WebhookDeclarationList(BaseModel):
    """One page of declared webhooks of the latest version of each process."""

    items: list[WebhookDeclaration]
    next_cursor: str | None


class SignInMethods(BaseModel):
    """Sign-in methods the deployment enables, without labels."""

    oidc: bool
    local: bool
    password_min_length: int


class CurrentUser(BaseModel):
    """Current account and effective database grants."""

    id: UUID
    display_name: str
    email: str | None
    groups: list[str]
    is_admin: bool
    has_local_password: bool
    locale: str | None


class LocaleChange(BaseModel):
    """The holder’s language as a BCP 47 tag, or null for no choice (ADR-0118)."""

    model_config = ConfigDict(extra="forbid")
    locale: (
        Annotated[
            str,
            Field(pattern=r"^[a-z]{2,3}(-[A-Z][a-z]{3})?(-([A-Z]{2}|[0-9]{3}))?$"),
        ]
        | None
    )


class Preferences(RootModel[StoredData]):
    """One interface’s settings for the caller, or changes to them (ADR-0119).

    In changes, a null value removes its key.
    """


class DirectoryPerson(BaseModel):
    """A login a process can name, with the display name of its account."""

    provider: str
    subject: str
    display_name: str
    is_active: bool


class DirectoryGroup(BaseModel):
    """A group a process can name, with the logins of its members."""

    name: str
    members: list[DirectoryPerson]


class Directory(BaseModel):
    """The logins and groups a designer can name in a process (ADR-0114)."""

    people: list[DirectoryPerson]
    groups: list[DirectoryGroup]
