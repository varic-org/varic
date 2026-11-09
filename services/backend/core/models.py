from django.db import models


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class BackgroundJob(TimestampedModel):
    """One task handed to `core.background.submit` on the threads backend (the desktop
    profile). Not a queue: the work runs on the in-process pool. This is the record that
    lets the next boot tell what the last process was holding when it died — see
    `core/boot_sweep.py`. Always empty on hosted, where celery owns the work."""

    class State(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'

    task = models.CharField(max_length=200)
    args = models.JSONField(default=list, blank=True)
    kwargs = models.JSONField(default=dict, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    # The server process that owns the row: see `core.background.boot_id`.
    boot_id = models.CharField(max_length=32)
    # Times a process started it. Bounds how often a boot re-drives the same job.
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True, default='')
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['state', 'finished_at'])]

    def __str__(self):
        return f'BackgroundJob {self.pk} [{self.state}] {self.task}'
