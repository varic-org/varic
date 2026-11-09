from django.db import models

from core.models import TimestampedModel


class Run(TimestampedModel):
    """Groups all RunJobs triggered by a single user action (one trigger = one Run)."""

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'

    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='runs')
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='runs')
    session = models.ForeignKey(
        'RunSession', null=True, blank=True, on_delete=models.SET_NULL, related_name='runs'
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    # Snapshot of the project's intelligence_level at claim time (so a mid-flight settings
    # change doesn't retroactively alter how an in-progress run was implemented).
    intelligence_level = models.CharField(max_length=20, default='low')
    # Resolved harness snapshot at claim time (name/worker_model/review_model/
    # premap_enabled/arch_review_enabled/agent_models). Same rationale: a mid-flight
    # harness edit or reassignment must not alter an in-progress run. null = pre-harness run.
    harness_config = models.JSONField(null=True, blank=True)
    # Snapshot of the project's execution_mode at claim time (same rationale: a mid-flight
    # cloud↔local toggle must not change the delivery host of an in-flight run).
    execution_mode = models.CharField(max_length=10, default='cloud')
    # Snapshot of the project's rulebook export at claim time (per-run provenance: the exact
    # rules this run conformed to). Edits apply to the NEXT run only — never retroactively.
    rulebook_export_hash = models.CharField(max_length=64, default='')
    rulebook_scan_commit = models.CharField(max_length=64, default='')
    rulebook_state_at_claim = models.CharField(max_length=20, default='none')
    # Snapshot of the project's EFFECTIVE ReasoningBank mode at claim (off|shadow|on). Same
    # rationale as the others: a mid-flight mode change must not retroactively alter how an
    # in-progress run treated lessons. Default 'off' = safe (older payloads / no setting).
    reasoningbank_mode = models.CharField(max_length=10, default='off')
    # Snapshot of the project's delivery_mode at claim (pr|branch): does the runner open a
    # PR after pushing, or just push the branch? Snapshotted so a mid-flight toggle can't
    # change how an in-flight run delivers. Default 'pr' = current behavior (older payloads).
    delivery_mode = models.CharField(max_length=10, default='pr')
    # Structural PR link: the URL of the PR the runner opened for this run's batch.
    # Denormalized from the first non-empty job pr_url when the run flips terminal, so
    # consumers (workflow resume, UI) never scrape logs. Blank in branch delivery-mode,
    # on failure, and for old runners that don't send it.
    pr_url = models.CharField(max_length=500, blank=True, default='')
    # Structured failure reason (honest workflow status): denormalized from the FIRST
    # failed job when the run flips terminal. kind ∈ infra|agent|delivery|timeout; blank
    # on success and for old runners that don't send it.
    error_kind = models.CharField(max_length=20, blank=True, default='')
    error_message = models.TextField(blank=True, default='')
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'runs'

    def __str__(self):
        return f'Run {self.pk} [{self.status}]'
