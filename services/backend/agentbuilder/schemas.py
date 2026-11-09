"""Workflow API schema (Level 0 — Seam 4).

The wire shapes for the workflow platform — what the builder canvas sends when it
saves a graph, and what the run views return. Schemas ONLY: no Router, no
endpoints. Freezing the shapes here lets the Level-1 API workstream wire handlers
without re-litigating the contract, and lets the frontend type against it early.

ninja `Schema` (pydantic-backed), one class per request/response shape, named by
role (`*In` / `*Row` / `*Out`) per the rulebook's API convention.

GOTCHA (do NOT add `from __future__ import annotations`): django-ninja evaluates
these annotations at import to build the OpenAPI schema, and on Python 3.13 the
stringized-annotation form breaks that evaluation. Use real `typing` generics.
"""

from typing import Any

from ninja import Schema
from pydantic import model_serializer

# --- graph spec (what the builder saves) -------------------------------------


class NodeSchema(Schema):
    """One node in the saved graph. `type` selects the NodeExecutor; `integration`
    + `capability` name a registry capability (never creds); `config` carries the
    node's static config, including any {{ ref }} bindings (resolved at run time,
    not here)."""

    id: str
    type: str
    integration: str | None = None
    capability: str | None = None
    config: dict[str, Any] = {}
    # Builder-only layout hint (auto-layout seed); ignored by the executor.
    position: dict[str, float] | None = None


class EdgeSchema(Schema):
    """A directed edge. `branch` labels which outlet of a control/gate node this
    edge leaves (e.g. 'true' / 'false', 'approved' / 'rejected'); None for a
    plain sequential edge."""

    source: str
    target: str
    branch: str | None = None


class WorkflowDefIn(Schema):
    """Create/update payload for a workflow definition."""

    project_id: int
    name: str
    nodes: list[NodeSchema] = []
    edges: list[EdgeSchema] = []
    is_active: bool = True


class LastRunSummary(Schema):
    """Compact summary of a workflow's most recent run — drives the LAST RUN chip
    in the listing. `status` is the raw WorkflowRun.status (the UI maps
    'awaiting_approval' → 'Waiting'). `summary` is a one-liner best-effort."""

    id: int
    status: str
    finished_at: str | None = None
    summary: str
    # Honest-status fields: first failed node one-liner + node tallies. reason is ''
    # when nothing failed; a 'handled' run has failed_count ≥ 1 with a summary like
    # 'coding node failed — handled'.
    reason: str = ''
    ok_count: int = 0
    failed_count: int = 0


class WorkflowDefRow(Schema):
    """A workflow definition as returned to the builder/list views."""

    id: int
    name: str
    version: int
    is_active: bool
    nodes: list[NodeSchema]
    edges: list[EdgeSchema]
    # 'user' (deletable) or 'default' (system-seeded, protected). `deletable` is the
    # derived flag the UI uses to hide the delete control; `hidden` reserves a future
    # show/hide toggle (False everywhere today).
    kind: str = 'user'
    deletable: bool = True
    hidden: bool = False
    # Populated only by the list view; null for a never-run workflow. get/create/update
    # leave it null (they don't compute it).
    last_run: LastRunSummary | None = None
    # Last ≤8 runs' statuses, oldest→newest (list view only) — the mini history strip.
    recent_statuses: list[str] = []


# --- run records (what the run views return) ---------------------------------


class NodeMetrics(Schema):
    """What a step spent on its model, every pass summed (R334) — the runner's vocabulary,
    so a runner ticket and a workflow step read the same. A count the API did not report
    and a price the seam does not know are null, never zero."""

    passes: int
    turns: int  # times the model was asked (a tool loop is one pass, many turns)
    calls: int  # tool reads + source calls — what the panel prints as "N calls"
    input_tokens: int | None = None
    cache_read: int | None = None
    cache_write: int | None = None
    output_tokens: int | None = None
    model: str = ''
    cost_usd: float | None = None


class NodeRunRow(Schema):
    """The execution record of one node within a run — drives the run timeline."""

    id: int
    node_id: str
    node_type: str
    status: str
    inputs: dict[str, Any]
    # A REPEATED step's outputs are a LIST of per-item results, not an object. Typed
    # `Dict[str, Any]` this raised a schema-validation error on the run-detail route for
    # any run containing a repeated step — a page that 500s after the work is done.
    outputs: dict[str, Any] | list[Any]
    error: str
    latency_ms: int | None = None
    # Null when the step made no model call — an action, a gate, a trigger.
    metrics: NodeMetrics | None = None
    # Served ONLY on the row named by `?trace=<node_id>` on the run detail, and ABSENT —
    # not null — everywhere else: the 5 s run poll must not re-download every step's
    # trace every tick (NODE_OBSERVABILITY_PLAN Phase 2). Each event is a dict with a
    # `kind` and, since PR-6, `t` (seconds since the step started); a pre-capture run's
    # events have no `t` and are served as stored.
    trace: list[dict[str, Any]] | None = None

    @model_serializer(mode='wrap')
    def _omit_absent_trace(self, handler):
        data = handler(self)
        if data.get('trace') is None:
            data.pop('trace', None)
        return data


class CodingTicket(Schema):
    """A coding ticket this run launched, with the ticket's OWN recorded spend — linked
    beside the run's model cost, never summed into it (NODE_OBSERVABILITY decision 4).
    `key` is the human id the launch step prints (`WF-31-1`); on this plane it IS the
    ticket's primary key, so it equals `ticket_id`. `cost_usd` is null until the runner
    reports one — never 0 for "unknown"."""

    ticket_id: str
    key: str | None = None
    cost_usd: float | None = None
    pr_url: str = ''


class WorkflowRunRow(Schema):
    """A workflow run summary."""

    id: int
    status: str
    trigger_payload: dict[str, Any]
    error: str
    node_run_count: int
    # WHICH WORKFLOW THIS RUN BELONGS TO. Null for an ad-hoc run, and for one whose
    # definition was deleted (the FK is SET_NULL). Added for the `?run=<id>` deep link: the
    # builder is opened AROUND a definition, so a link that names only a run cannot be
    # resolved without it — and iterating every definition's run list to find one is a
    # lookup the server can answer with a column it already has.
    definition_id: int | None = None
    # When the run started/finished (isoformat) — drives the runs-list "when" + duration.
    started_at: str | None = None
    completed_at: str | None = None
    # Honest-status fields (see LastRunSummary): first-failure one-liner + tallies.
    reason: str = ''
    ok_count: int = 0
    failed_count: int = 0
    # The sum of the steps' model spend. A launched coding ticket's cost is NOT in it —
    # linked beside it, never added (NODE_OBSERVABILITY_PLAN decision 4).
    cost_usd: float | None = None
    # One entry per launch_run step that named a ticket; `coding_cost_usd` is their sum,
    # null when there are none or any one is still unpriced.
    coding: list[CodingTicket] = []
    coding_cost_usd: float | None = None


class WorkflowRunDetail(WorkflowRunRow):
    """A run with its per-node records expanded."""

    node_runs: list[NodeRunRow]


# --- registry (server-driven node palette) -----------------------------------


class RegistryOut(Schema):
    """The connector registry flattened into picker-ready rows — the palette the
    builder renders. Mirrors Registry.offered_* (Seam 3), now including queries."""

    triggers: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    queries: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    #: What an agent step may be allowed to DO — served, never re-declared in TypeScript.
    #: A canvas carrying its own copy would offer a tool the engine does not have the
    #: moment the two drift, and the tool boundary is not a place to have two answers.
    tools: list[dict[str, Any]] = []
    # What a NEW agent node arrives pre-filled with, resolved server-side so the
    # builder never re-implements role→tier→provider routing in TypeScript and never
    # presents an empty required field. `agent_review_model` is the PR-review
    # flagship ('pr_review_agent'); `agent_default_model` is the cheap classifier the
    # free-form agent step already defaults to at run time. Additive and defaulted —
    # an older UI that reads neither is unaffected.
    agent_default_model: str = ''
    agent_review_model: str = ''
