"""The workflow-graph tables: the definition, a run of it, and each node's record.

The three classes are one lifecycle: a WorkflowDefinition fires a WorkflowRun, which
leaves a NodeRun per node it reaches.

A LEAF: it imports nothing from its siblings.
"""

from django.db import models

from core.models import TimestampedModel

# ---------------------------------------------------------------------------
# Workflow graph model (Level 0 — Seam 1)
#
# A WorkflowDefinition stores an arbitrary DAG of typed nodes
# (trigger / read / query / llm / agent / git / action / control / gate /
# evaluator) and the edges between them. The agent is just one node TYPE in that
# graph. WorkflowRun/NodeRun are the execution records: a WorkflowRun is one fire
# of the graph; each node it executes leaves a durable NodeRun so a paused run
# (human gate) can resume from a node without re-running anything upstream.
# ---------------------------------------------------------------------------


class WorkflowDefinition(TimestampedModel):
    """A user-built workflow: the serialized DAG (nodes + edges).

    `nodes` and `edges` are the portable graph spec the builder canvas produces
    and the executor consumes. Neither holds secrets — a node names an
    integration capability by manifest id (e.g. {"type": "action",
    "integration": "github", "capability": "post_comment"}); the host-bound
    Connection that actually holds creds is resolved at run time, never stored
    here.
    """

    owner = models.ForeignKey(
        'auth.User', on_delete=models.CASCADE, related_name='workflow_definitions'
    )
    project = models.ForeignKey(
        'devtools.Project', on_delete=models.CASCADE, related_name='workflow_definitions'
    )

    name = models.CharField(max_length=120)
    version = models.PositiveIntegerField(default=1)
    # [{"id": "n1", "type": "trigger", "integration": "...", "config": {...}}, ...]
    nodes = models.JSONField(default=list, blank=True)
    # [{"source": "n1", "target": "n2", "branch": "..."}, ...]
    edges = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    # last time the scheduler fired this workflow's cron trigger (None = never seen).
    # Drives the once-per-window guard in agentbuilder.tasks.tick_workflow_schedules.
    last_scheduled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'workflow definitions'

    def __str__(self):
        return f'WorkflowDefinition {self.pk} {self.name!r} v{self.version}'


class WorkflowRun(TimestampedModel):
    """One execution of a workflow graph (one trigger fire = one WorkflowRun).

    `spec` snapshots the resolved nodes+edges at trigger time so editing the
    definition later never rewrites how an in-flight run behaved. A run parks
    at AWAITING_APPROVAL when it reaches a gate node; resuming continues from the
    paused NodeRun.
    """

    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        AWAITING_APPROVAL = 'awaiting_approval', 'Awaiting approval'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        REJECTED = 'rejected', 'Rejected'
        # Terminal: the run completed, but ≥1 node failed and was routed down a
        # 'failure' edge (on_failure='continue') instead of failing the whole run.
        HANDLED = 'handled', 'Handled'
        # Terminal, honest (R12): the user stopped the run; it never presents as
        # succeeded. Remaining nodes are skipped, resume is a no-op.
        CANCELLED = 'cancelled', 'Cancelled'

    # Statuses a run can be cancelled FROM (everything non-terminal). Guard-by-
    # endpoint style — deliberately no LEGAL_TRANSITIONS map here.
    NON_TERMINAL_STATUSES = (Status.RUNNING, Status.AWAITING_APPROVAL)

    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='workflow_runs')
    #: The person who started it by hand; NULL when nobody did (a schedule, a webhook). A
    #: restricted connection serves the run only as this person (`connection_scope.usable`).
    started_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    project = models.ForeignKey(
        'devtools.Project', on_delete=models.CASCADE, related_name='workflow_runs'
    )

    # The workflow this run came from (nullable: ad-hoc/test runs may have none).
    definition = models.ForeignKey(
        'WorkflowDefinition', null=True, blank=True, on_delete=models.SET_NULL, related_name='runs'
    )
    # Resolved graph snapshot — {"nodes": [...], "edges": [...]}.
    spec = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RUNNING)
    # What woke the run (e.g. {"pr_ref": "owner/repo#42", "via": "cli"}). This is
    # the root context every {{ trigger.* }} binding resolves against.
    trigger_payload = models.JSONField(default=dict, blank=True)
    cost_usd = models.DecimalField(max_digits=14, decimal_places=8, null=True, blank=True)
    error = models.TextField(blank=True, default='')

    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'workflow runs'

    def __str__(self):
        return f'WorkflowRun {self.pk} [{self.status}]'


class NodeRun(TimestampedModel):
    """The execution record of a single node within a WorkflowRun.

    One per node the executor reaches. `outputs` is what downstream nodes bind to
    via {{ node_id.field }}; persisting it durably is what lets a gated run
    resume from the paused node without re-running upstream work. `node_id` is the
    node's id WITHIN the graph spec (not a DB pk), so a re-run/resume can find its
    prior NodeRun.
    """

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        RUNNING = 'running', 'Running'
        AWAITING_APPROVAL = 'awaiting_approval', 'Awaiting approval'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        SKIPPED = 'skipped', 'Skipped'

    run = models.ForeignKey('WorkflowRun', on_delete=models.CASCADE, related_name='node_runs')

    node_id = models.CharField(max_length=100)
    node_type = models.CharField(max_length=40)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    # Resolved inputs (after {{ ref }} binding) and the node's produced outputs.
    inputs = models.JSONField(default=dict, blank=True)
    outputs = models.JSONField(default=dict, blank=True)
    # Free-form execution trace (tool calls, model turns) for the run timeline.
    trace = models.JSONField(default=list, blank=True)
    cost_usd = models.DecimalField(max_digits=14, decimal_places=8, null=True, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    error = models.TextField(blank=True, default='')

    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']
        verbose_name_plural = 'node runs'

    def __str__(self):
        return f'NodeRun {self.pk} [{self.status}] {self.node_id} ({self.node_type})'
