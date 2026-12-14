# Prozesswerk Engine — Handover & Greenfield Brief

**Audience:** an agent (or engineer) bootstrapping a process-coordination engine **outside Windmill**.
**Status of the reference implementation:** working, deployed, in production use on one workspace — and *not* to be copied wholesale. §7 is the part that matters most.

---

## 1. How to read this

This document has two jobs, and they pull in opposite directions:

- **§2–§6** describe the engine that exists today, stated as portably as possible. The *semantics* there are hard-won and should be preserved: they were each derived from a bug that was observed, not from a specification.
- **§7–§9** argue for what a fresh start should do differently. Several of the current design's most defensible decisions are only defensible *given Windmill's constraints*. Remove Windmill and they become wrong.

Read §3–§6 to know what the engine must *do*. Read §7 before deciding how.

---

## 2. What exists today

A generic approval-step engine built on Windmill's **workflows-as-code** primitives. Its parts:

| part | what it is |
|---|---|
| `blocks` | a Python library (`Plan`, `StepSpec`, `Act`, `Outcome`, `run_plan`, `Store`, `Hooks`). No `main`; imported by absolute path. |
| process flows | one script per process, each a `Plan` of `StepSpec`s driven by `run_plan`. |
| a Svelte app | the worklist ("what waits on me") and the form an actor fills in. |
| a reaper | settles runs whose host job died without cleaning up. |
| three tables | `approvals.runs` / `.steps` / `.acts` — the whole state of every run. |

A **run** is an instantiation of a **plan** (the template). A plan is a mapping of step name → `StepSpec`, plus an entry point. Each tick of the engine advances one step: enter it, run it, exit it.

It works. What it does **not** have is deadlines, escalation, template versioning, or any concurrency guarantee — all four of which are on the user's requirement list (§5.7).

---

## 3. The domain, independent of any host

These are the concepts worth keeping. They are the engine's actual contribution.

### 3.1 A step is one actor doing one thing

> **A step is one actor.** A requirement that spans actors — "n people must have approved" — is never a per-actor step carrying a quorum count. It is a **separate, later `join` step** that folds the earlier steps' results.

This is the load-bearing idea. It means:

- the worklist is `SELECT … WHERE state = 'waiting' AND actor = $me` — one indexed read, never a walk over every run;
- "who is this waiting on" has exactly one answer per row;
- quorum, unanimity, and majority are *folding rules over a list of acts*, not state on a step. They compose.

The moment a step is asked of three people *and* carries a "2 of 3" rule, the row no longer has one actor, the worklist query stops working, and the count has to be re-evaluated on every act.

### 3.2 Four kinds of step

| kind | who acts | produces |
|---|---|---|
| `approval` | a human: approve / reject, optionally filling fields | one `Act` per actor |
| `collect` | a human: submits fields, no reject branch | one `Act` per actor |
| `join` | nobody — folds earlier steps' acts | `met` / `unmet` |
| `action` | nobody — an automated task | an arbitrary value |

### 3.3 The outcome vocabulary

A step settles on exactly one of:

`approved` `rejected` `expired` `submitted` — what one actor did
`met` `unmet` — what a join decided
`done` — what an action did
`incomplete` — the actor acted, but a required field never arrived
`invalid` — the fields arrived but do not satisfy the step's own declaration

**These are the keys of the routing table.** A plan maps outcome → next step (or `None` to end). This is why the vocabulary is closed: an outcome with no route is a run that cannot proceed.

### 3.4 Where a step goes next is *data*

`next: {outcome → step name}`. Empty means "continue in declaration order". A terminal step must say so explicitly (`{done: None}`) — an empty routing table means "fall through", not "stop".

---

## 4. The portable data model

Three tables, and nothing else. This shape is host-independent and is the recommended starting point.

```sql
runs (
  run_id      uuid PRIMARY KEY,
  template    text NOT NULL,        -- which template
  template_version text NOT NULL,   -- ADDED — see §7.3
  title       text,
  owner       text,
  status      text NOT NULL,        -- running | done | failed | canceled
  cursor      text,                 -- which step it is on
  started_at  timestamptz NOT NULL,
  updated_at  timestamptz NOT NULL,
  lease_expires_at timestamptz      -- ADDED — see §7.1
);

steps (
  run_id     uuid NOT NULL REFERENCES runs,
  step       text NOT NULL,
  visit      integer NOT NULL,      -- which pass over this step
  actor      text NOT NULL,         -- ONE actor per row
  kind       text NOT NULL,
  state      text NOT NULL,         -- entered | waiting | settled
  visible    text NOT NULL,         -- actor | all
  fields     jsonb NOT NULL,        -- the declaration, defaults RESOLVED
  value      jsonb,
  outcome    text,
  due_at     timestamptz,           -- ADDED — see §7.6
  entered_at timestamptz,
  settled_at timestamptz,
  PRIMARY KEY (run_id, step, visit, actor)
);

acts (
  run_id  uuid NOT NULL REFERENCES runs,
  step    text NOT NULL,
  visit   integer NOT NULL,
  actor   text NOT NULL,
  outcome text NOT NULL,
  data    jsonb NOT NULL,
  at      timestamptz NOT NULL,
  PRIMARY KEY (run_id, step, visit, actor)
);
```

The worklist index is the point of the whole schema:

```sql
CREATE INDEX steps_waiting_actor ON steps (actor) WHERE state = 'waiting';
```

**`acts` is the audit trail.** It is append-only and one row per act. Everything else is a projection that can be rebuilt from it (see §7.2).

**`visit`** exists so a re-entered step does not collide with its earlier attempt. A step routed back to itself (because it came back `incomplete`) gets `visit + 1`.

---

## 5. The engine's required behaviours

This is the specification. Each rule below exists because its absence produced a real bug.

### 5.1 The workflow enforces the form, not the surface

After every actor has acted, the engine grades the step **against the step's own declaration**, in this order:

1. a refusal or a timeout decides first (`rejected` / `expired` / `unmet`);
2. a required field that never arrived → `incomplete`;
3. a value that does not fit its declared type / enum / reference → `invalid`;
4. the template's own validation rule (a date in a window, an amount within a limit) → `invalid`;
5. otherwise → `approved`.

**Enforcing here, and not in the collecting surface, is the point.** An approval page, a custom app, and a hand-made API call must all satisfy the same rule. Any design that validates in the UI will be bypassed by the second client.

> **A blank value is not a value.** `""`, `null`, `[]` are all "not answered". An untouched date or person picker submits exactly this shape, and an emptiness check that only tests `is None` lets it through.

### 5.2 A run must never be *ended* by data that was never provided

The original bug: a step with two required fields, submitted empty, produced `incomplete` — and the template routed `incomplete → None`, so **the run ended**. An actor who simply had not finished the form had, in effect, cancelled the process.

> `incomplete` and `invalid` must route **back to the step** (or to a repair step), never to the end.

### 5.3 Refusing to guess beats guessing

Two places where this rule is load-bearing:

- **A date phrase that cannot be parsed is an error**, not a fallback to midnight. A moment off by hours looks entirely plausible, and a template default is written once and never looked at again.
- **A timezone name that is not a known IANA zone is an error**, not a fallback to UTC.

This is a general principle for the engine: *a silently wrong value is worse than a failure*, because the failure is visible and the wrong value is not.

### 5.4 Identity: one canonical value per person

> A person has **exactly one** identity, decided in exactly one place, and everything that names a person goes through it.

In the reference implementation this is the lower-cased full email address. It is **the one decision in the current design that a fresh start should change** (§7.4) — but the *rule* stands: one function decides identity, and no code path anywhere else is permitted to construct an actor identifier. Every bug of the form "the worklist was empty for someone who really was waiting" traced back to a second place guessing identity differently.

### 5.5 A waiting step's credential is derived, never stored

A resume URL is a **bearer token**: whoever holds it acts *as the named actor*. Therefore:

- it is **never written to the database** (which is readable by everyone who can reach it);
- it is **never sent to a browser**;
- it is **never sent to a webhook** — a webhook is an external system that may forward what it receives to a person.

Notifications carry a **credential-free deep link** into the app instead. The app asks the viewer who they are and lets them act only on a step that is theirs.

**Minting must check entitlement.** The reference implementation's raw primitive takes a step key and an actor with no row to compare against, so it cannot check; the checked path reads the actor *from the step's own row* and refuses when the caller names anybody else. Build the checked one; treat the raw one as internal.

### 5.6 A dead run must not hold a step open

A run whose host process is killed never runs its cleanup, so its rows stay as they were — the run says `running`, its step says `waiting` — and the worklist offers a step nobody can take, through a dead link.

The reaper is deliberately conservative: **it settles a run only when it can positively establish that the run behind it is over.** Anything it cannot establish, it leaves alone. The cost of a stale row is a confusing line in a list; the cost of settling a live one is a step nobody can approve any more.

> **In the reference implementation this requires asking the host's job API.** That is the single biggest structural weakness of the current design — see §7.1.

### 5.7 What the engine still owes (from the requirement list)

Not implemented today. A fresh start should treat these as core, not as extensions:

- **Deadlines.** A step declares when it is due. Post-deadline behaviour is part of the template.
- **Escalation.** What happens when a step expires: re-ask, ask someone else, escalate to a role, fail the run. As *data*, per step.
- **Revert / re-entry policy.** The plumbing exists (`visit` + routing); *who* may trigger a re-entry is missing.
- **Concurrency.** Two actors acting on the same step simultaneously is currently unguarded.

---

## 6. Standards for the template format (the bonus)

The requirement: *"steps, the data they must collect, the conditions under which they can complete, what happens next, what happens post-deadline, how to escalate."*

**Every one of those is a first-class concept in BPMN 2.0.** That is not a coincidence — it is what BPMN was designed to express.

| requirement | BPMN 2.0 |
|---|---|
| individual steps | `bpmn:UserTask` (human), `bpmn:ServiceTask` (automated), `bpmn:ManualTask` |
| data to collect | task-local form definitions (`camunda:formKey` / `formField`, or a JSON Schema extension element) |
| conditions to complete | `bpmn:SequenceFlow` + `conditionExpression`; `bpmn:ExclusiveGateway`, `bpmn:InclusiveGateway`, `bpmn:ParallelGateway` |
| what happens next | sequence flows (the routing table, as a graph) |
| **post-deadline** | **`bpmn:BoundaryEvent` + `bpmn:TimerEventDefinition`** — interrupting or non-interrupting, attached to a task. This is exactly "what happens if it isn't done in time". |
| **escalation** | **`bpmn:EscalationEventDefinition` + `bpmn:Escalation`** — a named escalation with a code, catchable by an enclosing scope. First-class, not bolted on. |

### Recommendation

**Use BPMN 2.0 as the template format, restricted to a documented profile.** Pair it with **DMN 1.3** for the routing and completion conditions.

- **BPMN for the process**: steps, ordering, gateways, boundary timers, escalations.
- **DMN for the decisions**: "conditions under which they can complete" and any routing that depends on data. DMN decision tables with FEEL expressions are the standard way to express these, and they are *reviewable by non-engineers* — which matters, because process rules are business rules.
- **JSON Schema for the collected data** (the reference implementation already does this; keep it).

**Define a profile and validate against it.** Do not implement all of BPMN — its full semantics are enormous. Support: start/end events, user tasks, service tasks, exclusive and parallel gateways, boundary timer events, escalation events, sequence flows with conditions. **Reject anything outside the profile at load time**, loudly. A tractable subset with a validator is worth far more than a partial implementation of the whole spec.

### Tooling worth knowing

- **`bpmn-js`** (bpmn.io, MIT-style) — a BPMN 2.0 viewer *and* modeler for the browser. `importXML` / `saveXML` / `saveSVG`. Built on `bpmn-moddle` (XML ↔ model) and `diagram-js`. **This gives you a free template-authoring UI** instead of hand-writing JSON or XML — a large practical win, and an argument for BPMN over a bespoke format even if you never adopt a full engine.
- **`dmn-js`** — decision-table viewer/editor, same family.
- **`@hbtgmbh/dmn-eval-js`** — embeds a DMN decision-table evaluator in JS. S-FEEL based; supports hit policies FIRST, UNIQUE, RULE ORDER, COLLECT (no aggregation). Evaluate the caveats before depending on it.

### Alternatives considered

| standard | verdict |
|---|---|
| **CNCF Serverless Workflow** | JSON/YAML-native, much less verbose than BPMN XML, has states / switch / events / timeouts. The right answer *if* XML is a dealbreaker or you want JSON-only templates. Weaker on the human-task and form side, and less mature tooling. |
| **CMMN 1.1** | Case management — for knowledge-worker processes whose order is not fixed. Approval processes often *are* case-like, so worth knowing, but the sequencing here is genuinely fixed. Overkill. |
| **Workflow patterns / XPDL, BPEL** | dead. |
| **A bespoke JSON format** | what the reference implementation effectively has. Fast to build, and it will end up reinventing gateways, timers, and escalation — worse, and with no tooling. |

### Adjacent standards to adopt

- **Timers/durations: ISO 8601** (`PT4H`, `P3D`) — this is what BPMN timer definitions use natively. For recurrence, **RFC 5545 `RRULE`**.
- **Timestamps: RFC 3339.** Store `timestamptz`; never store a local wall-clock time without its offset.
- **Events/notifications: CloudEvents** as the webhook envelope — a standard wrapper beats a bespoke one, and it is trivially versioned.
- **Identity: the OIDC `sub` claim** — see §7.4.
- **Directory sync: SCIM**, if the engine ever needs to read a user directory.

---

## 7. What I would do differently from scratch

The current design is coherent, but a meaningful fraction of its shape is a *response to Windmill's constraints* rather than a good design. Remove the host and these become liabilities.

### 7.1 Own your own liveness. Do not derive it from someone else's job API.

**Today:** the engine's in-memory state is the source of truth for the machine, and the tables are "for readers". So when a run dies, the only way to know is to ask Windmill whether the job is still alive — the reaper calls `get_job` and classifies the answer.

That is a coupling to a foreign system's internal state, and it makes the engine's correctness depend on another service's API semantics (including parsing a `404` message string to detect a purged job).

**Instead:** a run holds a **lease**. The worker running it renews `lease_expires_at` on a short interval. "Is this run dead?" becomes a single query — `WHERE lease_expires_at < now()` — with no external call, no grace-period guesswork, and no string matching on error messages. This is the standard shape for this problem and it removes the entire reaper's fragility.

### 7.2 Make the run a fold over an event log, not a dict that is never written.

**Today:** the run's state is a plain dict held in memory for the duration of the run and **never persisted**. The machine is re-derived on replay from the template. This is elegant — it means nothing has to be stored to resume — and it is *undebuggable*. When a run misbehaves there is nothing to look at, and "what actually happened" can only be answered by re-running the logic in your head.

**Instead:** an append-only `events` table (`run_id`, `seq`, `type`, `payload`, `at`). Current state is a fold over that log. You get, for free: full replay, a real audit trail, time-travel debugging, and the ability to add a new projection without migrating the old one. The reference implementation's `acts` table is already a partial version of this idea — generalise it to *all* state transitions.

### 7.3 Version the template, and pin each run to the version it started with.

**Today:** a plan is code, addressed by name. A run that is waiting mid-flight resumes against whatever the template *is now*.

This is a genuine correctness hole: a run's semantics can change under it while it waits. Fix it by storing the template with an immutable version and recording `template_version` on the run at start. Resuming reads the pinned version. (Worth verifying how the current host handles a suspended run across a redeploy — but an engine you own should not depend on that answer.)

### 7.4 Stop using an email address as a primary key.

**Today:** a person's identity is their lower-cased email address, everywhere.

This was **correct for this codebase** — I defended it at length, and the defence holds: Windmill's user list exposes emails while its group API returns usernames, so the address was the only join key available, and every alternative was a guess that failed in production.

**But it is the wrong key.** An email is mutable, reassignable, and not guaranteed unique across an identity provider. The right answer is the **OIDC `sub` claim**: stable, opaque, never reassigned. Email becomes an *attribute* used for display and notification — not the identity.

Keep the *rule* from §5.4 (one function decides identity; nothing else may construct one). Change *what* it decides.

### 7.5 Do not leak the host's replay model into the domain.

**Today:** a step's key is `<step>.<visit>.<actor index>`, where the index is the position the driver enumerated the actor at. That index exists because the host's checkpointing needs unique keys. The consequence is a documented footgun — "`ask.1` is rejected, `ask.1.0` is right" — and a real bug: a caller that rebuilt the index by *sorting* silently asked for the wrong actor's approval.

**Instead:** the domain names a step and an actor. Whatever keying the engine's checkpointing or idempotency needs is **internal**, and must not be part of any address that leaves the engine. An address that a caller can construct wrongly is an address that will be constructed wrongly.

### 7.6 Make deadlines first-class, because they are in the requirements.

**Today:** the enter slot carries a `deadline` field that is always `None`, and the design doc lists due dates as "later work". Escalation is absent entirely.

Given the requirement list explicitly names post-deadline behaviour and escalation, this was the wrong thing to defer. `due_at` should be an indexed column, a scheduler should fire on it, and the escalation policy should be data on the step. With BPMN (§6) you would not design this at all — it is a boundary timer event.

### 7.7 Enforce the vocabulary where the data lives.

**Today:** state values are Python `StrEnum` members. They compare equal to strings, so it works — but the database has no constraints. A typo in a write silently creates a new state that no query matches, and the run becomes invisible rather than broken.

**Instead:** `CHECK` constraints or Postgres enum types, generated from one source of truth. The vocabulary should be enforced by the database, because the database is where it is *read*.

### 7.8 One table for "what did this step produce".

**Today:** an approval's acts live in `acts` and a join's verdict lives in `steps.value`, so "what did this step produce" has two answers depending on the step's kind. It is deliberate (a list value is not duplicated) but it is a special case that every reader has to know.

**Instead:** one shape. Either always write a value row and let acts reference it, or derive everything from the event log (§7.2).

### 7.9 Separate "the actor did not answer" from "the answer was bad" in the *routing*, not just the label.

**Today:** `incomplete` and `invalid` are distinct outcomes that, in practice, route identically (re-ask). The distinction is real but only visible in the audit trail.

**Instead:** one `reask` outcome carrying a structured **reason** (`{missing: [...]}`, `{invalid: [{field, why}]}`). The reason is what a UI needs to show the actor *what to fix*; the outcome is what the engine routes on. As it stands, an actor told "incomplete" has to guess which field was missing.

### 7.10 Smaller things

- **Concurrency is unguarded.** Two actors acting on the same step at once should be resolved by the database (a conditional update on `state = 'waiting'`), not by hope.
- **`Plan.max_visits = 10` is a blunt loop guard.** An actor who genuinely cannot answer gets asked ten times and then the run raises. A retry *budget* with an escalation path is the honest model.
- **The best-effort store is a sharp edge.** Every write prints and returns on failure, so a run whose writes all fail works and is invisible. That was right when the tables were a projection; it is wrong once they are the only store. Writes that matter must fail loudly.

---

## 8. Build vs buy

Before building, evaluate these honestly. The engine described here is not exotic, and several products implement its semantics with far more rigour.

| option | why consider it | why not |
|---|---|---|
| **Camunda 8 / Zeebe** | BPMN-native, durable, job-worker model — bring your own workers, keep your domain logic. Solves §7.1–7.3, §7.6 out of the box. | Operationally heavy; you inherit its versioning and upgrade path. |
| **Flowable / Camunda 7** | Mature BPMN engine, embeddable, Java. | JVM dependency; embedded engines drift into being a platform. |
| **Temporal / Cadence** | The canonical durable-execution engine; code-as-workflow, exactly the shape the current design approximates. Best-in-class replay and versioning. | Not BPMN; templates become code, which loses the non-engineer-reviewable property. |
| **CNCF Serverless Workflow runtimes** (SonataFlow, Synapse) | JSON-native workflow, lighter than BPMN. | Less mature; weaker human-task story. |
| **A BPMN engine library in-process** | Keep BPMN templates, own the runtime. | Evaluate carefully — library maturity varies a lot. |

**The honest question to answer first:** is the differentiator the *engine*, or the *domain model* (one actor per step, the act log, the worklist, the escalation policy)? If it is the domain model, adopt a BPMN engine and keep your domain model as the layer above it. If it is the engine, build — but build it with a lease, an event log, and a versioned template (§7.1–7.3), or you will re-derive the same bugs.

---

## 9. Testing the engine

The reference implementation's most valuable asset is its **test script** — a four-step plan (approval → approval → join → action) that exercises the whole machine end to end and is safe to run for real.

Keep this shape. A conformance suite should cover, at minimum:

- a required field never arriving → `reask`, and the run **continues**;
- a wrong-typed value → `reask`, and the run **continues**;
- a rejection → the rejection route;
- a timeout → the timeout route;
- a join folding three acts → `met` / `unmet`;
- a re-entered step getting a fresh `visit` and **not** colliding with its earlier attempt;
- an actor who is not the step's actor being **refused** the ability to act;
- a run whose worker dies being settled by the reaper, and a run genuinely waiting **not** being settled;
- a deadline passing → the escalation path fires.

Every one of those corresponds to a rule in §5. That is the point: the rules are the tests.

---

## 10. Open questions to resolve before building

1. **BPMN profile**: exactly which element subset is supported, and how is a template outside it rejected?
2. **Where do the routing conditions live** — BPMN gateway conditions, DMN decision tables, or both? (Recommendation: DMN for anything data-dependent, gateway conditions for simple cases.)
3. **How are forms declared** — a BPMN extension element carrying JSON Schema, or a referenced schema document?
4. **Escalation target vocabulary** — a role, a person, a group, a queue? This is an organisational question, not a technical one, and it should be answered by the people who run the processes.
5. **Identity provider** — which IdP, and does it expose a stable `sub`? (§7.4 assumes it does.)
6. **Deadline semantics** — calendar time or working hours? "Next Thursday at 10:30 Europe/Berlin" suggests the organisation thinks in calendar time; a business-hours calendar is a much larger commitment.
7. **Multi-tenancy** — one engine per workspace/organisation, or shared with row-level isolation?
