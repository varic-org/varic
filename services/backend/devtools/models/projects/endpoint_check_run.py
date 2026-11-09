import uuid

from django.db import models

from core.models import TimestampedModel


class EndpointCheckRun(TimestampedModel):
    """One press of Test server: the checks running against one model, in the background.

    The key rides ENCRYPTED on the row (`secret_enc`, `devtools/crypto`) and is wiped when
    the run ends — the task's argument is this row's id and nothing else, because a desktop
    `BackgroundJob.args` is plaintext JSON and celery args cross Redis in the clear. Results
    hold the redacted evidence, are read only by the person who started the run, and the
    row is pruned after a day (`endpoint_checks.prune`). `fingerprint` binds a finished run
    to exactly what it tested, so a save can adopt it instead of testing again.
    """

    class State(models.TextChoices):
        QUEUED = 'queued'
        RUNNING = 'running'
        DONE = 'done'
        FAILED = 'failed'
        CANCELLED = 'cancelled'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    started_by = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='+')
    # Null for the create wizard: there is no project yet.
    project = models.ForeignKey(
        'devtools.Project', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    # Set (and `project` null) for a test of a workspace's saved server: where `stored` records.
    workspace = models.ForeignKey(
        'devtools.Workspace', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    kind = models.CharField(max_length=40)
    fingerprint = models.CharField(max_length=64)
    # Which server it tests (keyed hash of the canonical address): one run per server at a
    # time, because two on one GPU skew each other (H3).
    server = models.CharField(max_length=64, blank=True, default='', db_index=True)
    model = models.CharField(max_length=300, blank=True, default='')
    tested_model = models.CharField(max_length=300, blank=True, default='')
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    seq = models.PositiveIntegerField(default=0)
    # check id -> its row, each carrying the `seq` it arrived at.
    results = models.JSONField(default=dict, blank=True)
    report = models.JSONField(default=dict, blank=True)
    secret_enc = models.BinaryField(null=True, blank=True, editable=False)
    cancel_requested = models.BooleanField(default=False)
    # Run against the project's SAVED connection: its result is added to that connection's
    # per-model summary when it ends (D2), with no save step.
    stored = models.BooleanField(default=False)
    finished_at = models.DateTimeField(null=True, blank=True)
    # Why a FAILED run did not finish (a fixed sentence; never a server's words).
    error = models.CharField(max_length=300, blank=True, default='')
    # What the run is waiting on right now, for the panel ("loading the model…"); '' when nothing.
    note = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        indexes = [
            models.Index(fields=['started_by', 'state']),
            models.Index(fields=['created_at']),
        ]
