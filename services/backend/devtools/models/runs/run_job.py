from django.db import models

from core.models import TimestampedModel

from ..tickets.ticket import DevToolsTicket


class RunJob(TimestampedModel):
    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'

    run = models.ForeignKey(
        'Run',
        on_delete=models.CASCADE,
        related_name='jobs',
        null=True,
        blank=True,
    )
    ticket = models.ForeignKey(DevToolsTicket, on_delete=models.CASCADE, related_name='run_jobs')
    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='run_jobs')
    project = models.ForeignKey(
        'Project',
        on_delete=models.CASCADE,
        related_name='run_jobs',
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    claimed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    # A person asked for this job to stop (`ticket_stop`). The runner reads it from
    # `/runner/jobs/stop-requests/` and reports the job failed/stopped.
    cancel_requested = models.BooleanField(default=False, db_default=False)
    # The runner that claimed it advertised `stop` (`?caps=`). Without it nobody would
    # ever act on `cancel_requested`, so a stop settles the job at once instead.
    can_stop = models.BooleanField(default=False, db_default=False)
    log_text = models.TextField(blank=True, default='')
    # Externalized log storage (logstore.py). log_text is kept as a read-fallback
    # for old rows + the write-path fallback if the store is unreachable.
    log_uri = models.CharField(max_length=1024, blank=True, default='')
    log_size_bytes = models.PositiveIntegerField(null=True, blank=True)
    log_stored_at = models.DateTimeField(null=True, blank=True)
    # ReasoningBank provenance: lesson ids this job's worker saw at recall time
    # (for a later "did it help" eval). Populated on completion.
    recalled_lesson_ids = models.JSONField(default=list)
    # Per-run injected-context provenance (§2.4, non-negotiable): {"kb_ids": [...],
    # "lesson_ids": [...]}. Records what was ACTUALLY put in the prompt, never what was
    # available — the shadow-mode bug generalised (a recalled-but-not-injected lesson
    # must never appear here). kb_ids is stamped at claim, when the knowledge block is
    # rendered into the job payload; lesson_ids fills in at completion, because lessons
    # are recalled by the runner AFTER the claim and only reach the prompt when the run's
    # ReasoningBank mode is 'on'. An in-flight job therefore shows lesson_ids [] = "not
    # known yet", which is honest; a shadow/off run ends with [] = "none were injected".
    injected_context = models.JSONField(default=dict)
    # Structural PR link reported by the runner on completion (CompleteJobRequest.pr_url).
    # Blank for branch delivery-mode, failures, and old runners that don't send it.
    pr_url = models.CharField(max_length=500, blank=True, default='')
    # Why the connected account opened `pr_url` when Varic was chosen to; '' otherwise.
    pr_note = models.CharField(max_length=300, blank=True, default='', db_default='')
    # Structured failure reason reported by the runner on completion (honest workflow
    # status). kind ∈ infra|agent|delivery|timeout; blank on success / old runners.
    error_kind = models.CharField(max_length=20, blank=True, default='')
    error_message = models.TextField(blank=True, default='')
    # A delivery GitHub refused: why (`runner/push_failure.py` KINDS; '' on an old runner),
    # GitHub's own words trimmed to read, and the branch name that push used ('' = the
    # workstream's own).
    delivery_failure_kind = models.CharField(max_length=32, blank=True, default='')
    delivery_server_text = models.TextField(blank=True, default='')
    delivery_tried_name = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'run jobs'

    def __str__(self):
        return f'RunJob {self.pk} [{self.status}] — {self.ticket_id}'
