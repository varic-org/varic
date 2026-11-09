"""The workflow-graph tables: the definition, a run of it, each node's record, and the
coding-run callback that lets a parked run resume.

Lifted out of `models.py` unchanged, and the four classes are kept together because
they are one lifecycle: a WorkflowDefinition fires a WorkflowRun, which leaves a
NodeRun per node it reaches, and a `launch_run` node parks behind a
WorkflowRunCallback. `NodeRun` and `WorkflowRunCallback` sat after `Connection`/`Skill`
in the original file — definition ORDER is not identity for a Django model (every FK
here is declared by string and resolved lazily), so grouping them by lifecycle costs
nothing and `makemigrations --check` stays clean.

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

    class Kind(models.TextChoices):
        # A normal user-built workflow — freely editable and deletable.
        USER = 'user', 'User'
        # A system-seeded "default" workflow that ships with the project (e.g. the
        # Slack '@varic …' handler). Cannot be deleted; shown in the list today.
        DEFAULT = 'default', 'Default'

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
    # 'user' (default) = deletable; 'default' = system-seeded and protected from
    # deletion. A slug (max_length=40) identifying which seeded workflow this is,
    # so re-seeding updates in place instead of creating a duplicate. Empty for
    # user workflows.
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.USER)
    seed_key = models.CharField(max_length=40, blank=True, default='')
    # Reserved: hide a default workflow from the user's list without deleting it.
    # Always shown for now (all seeds set hidden=False).
    hidden = models.BooleanField(default=False)
    # Set True when a user edits a `default` workflow, so `--resync` skips it and
    # never clobbers their changes (a fresh materialize sets it False).
    customized = models.BooleanField(default=False)
    # last time the scheduler fired this workflow's cron trigger (None = never seen).
    # Drives the once-per-window guard in agentbuilder.tasks.tick_workflow_schedules.
    last_scheduled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'workflow definitions'
        constraints = [
            # At most ONE predefined default per (project, seed_key) — makes the
            # get_or_create in ensure_default_workflows() race-safe on the hot
            # list/webhook paths. User workflows (kind='user', seed_key='') are
            # unconstrained.
            models.UniqueConstraint(
                fields=['project', 'seed_key'],
                condition=models.Q(kind='default'),
                name='uniq_default_workflow_per_project',
            ),
        ]

    def __str__(self):
        return f'WorkflowDefinition {self.pk} {self.name!r} v{self.version}'

    @property
    def deletable(self) -> bool:
        """Default (system-seeded) workflows are protected from deletion."""
        return self.kind != self.Kind.DEFAULT


class WorkflowRun(TimestampedModel):
    """One execution of a workflow graph (one trigger fire = one WorkflowRun).

    `spec` snapshots the resolved nodes+edges at trigger time so editing the
    definition later never rewrites how an in-flight run behaved (same provenance
    rationale as devtools.Run.rulebook_export_hash). A run parks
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
    cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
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
    cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    error = models.TextField(blank=True, default='')

    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']
        verbose_name_plural = 'node runs'

    def __str__(self):
        return f'NodeRun {self.pk} [{self.status}] {self.node_id} ({self.node_type})'


class WorkflowRunCallback(TimestampedModel):
    """Correlation record between a coding-runner ticket and a parked WorkflowRun.

    Written by the `launch_run` node right before it raises PauseSignal; consumed by
    the resume task that devtools.complete_job enqueues when the coding Run flips
    terminal. The `state` transition is the idempotency lock: the resume task (and the
    TTL reaper) claim a callback with an atomic pending→fired/expired UPDATE, so a
    double-fired complete_job (two jobs racing all_terminal, Slack-style retries later)
    can never resume — or post back to — the same workflow twice.
    """

    class State(models.TextChoices):
        PENDING = 'pending', 'Pending'  # workflow parked, coding run in flight
        FIRED = 'fired', 'Fired'  # resume task claimed it (terminal)
        EXPIRED = 'expired', 'Expired'  # TTL reaper claimed it (terminal)

    workflow_run = models.ForeignKey(
        'WorkflowRun', on_delete=models.CASCADE, related_name='run_callbacks'
    )
    # The parked launch_run node this callback resumes (NodeRun looked up by node_id).
    node_id = models.CharField(max_length=100)
    # The coding ticket whose Run completion fires this callback. CASCADE: deleting the
    # ticket orphans the wait — the reaper's TTL is the backstop for the parked run.
    ticket = models.ForeignKey(
        'devtools.DevToolsTicket', on_delete=models.CASCADE, related_name='workflow_callbacks'
    )
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    fired_at = models.DateTimeField(null=True, blank=True)

    # Node-owned delivery override this launch requested (provenance + resume context). The
    # runner's actual delivery is stamped on the Run at claim; these record what the node
    # asked for. mode ∈ {'pr','branch'}; base_branch '' = the project's default branch.
    delivery_mode = models.CharField(max_length=10, default='pr')
    delivery_base_branch = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'workflow run callbacks'
        indexes = [models.Index(fields=['state', 'ticket'])]

    def __str__(self):
        return f'WorkflowRunCallback {self.pk} [{self.state}] run={self.workflow_run_id} ticket={self.ticket_id}'
