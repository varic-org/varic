from django.db import models

from core.models import TimestampedModel


class ProjectSetupRecipe(TimestampedModel):
    """How a project runs, once varic has watched it work (one per Project).

    Truth lives where the project lives: a cloud project's recipe is THIS ROW, and a
    `setup.varic.json` file is only an export. A local project inverts that — the file at the
    repo root is the truth and this row does not exist.

    Lifecycle columns are copied from `ProjectRulebook` deliberately, so the two per-project
    artifacts behave the same way and nobody has to learn a second set of words. Ownership is
    the same shape too: the whole workspace can read it, only the owner mutates it.

    **`verified_status` is the only field that decides anything.** A row exists as soon as a
    capture is attempted; `ok` is written only when the end-predicate set passed in the same
    run on the same machine (R370). Every step exiting zero is never sufficient.
    """

    class VerifiedStatus(models.TextChoices):
        NEVER = 'never', 'Never verified'
        OK = 'ok', 'Verified'
        FAILED = 'failed', 'Failed'

    class RunState(models.TextChoices):
        """Whether a capture is going, and how the last one ended.

        The local plane keeps this in process memory (`setup_session.status_extras`) because a
        desktop run happens inside the process serving the request. A cloud run happens on
        another box entirely, so the row is the only place both the worker and the web tier can
        see it — and it is the same row, so "is it running" has one answer per project.
        """

        IDLE = 'idle', 'Idle'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        #: A person pressed Stop and nothing was proved: an ending, not a failure.
        STOPPED = 'stopped', 'Stopped'
        #: A conversation nobody spoke to for 30 minutes: torn down, transcript and digest kept
        #: in `run_detail`, and the next message resumes it.
        PAUSED = 'paused', 'Paused'

    project = models.OneToOneField('Project', on_delete=models.CASCADE, related_name='setup_recipe')

    #: v1's whole SetupRecipe. The planner that produced it was deleted on 2026-09-20; the
    #: column stays because rows captured before then still hold one, and dropping it would
    #: throw away the only record of how those projects ran.
    recipe = models.JSONField(default=dict, blank=True)
    schema_version = models.PositiveIntegerField(default=1)

    #: What setup v2 produces, and the reason this row exists at all for a cloud project.
    #:
    #: A LOCAL project keeps these as files in its own checkout (`.varic/SETUP.md` and
    #: `.varic/setup.json`) and shares them through git, because `orchestrator/cloud.py` holds
    #: that local project data never reaches varic.ai. A CLOUD project has no checkout to keep
    #: them in and its data already lives here, so the row is the right home rather than a
    #: mirror of one.
    #:
    #: `runbook` is the prose a person reads and edits; `plan` is the same knowledge in the
    #: form a machine runs (commands with repo-relative paths, plus the end check that says
    #: what working means). Both travel; neither carries a host observation.
    runbook = models.TextField(blank=True, default='')
    plan = models.JSONField(default=dict, blank=True)

    verified_status = models.CharField(
        max_length=16, choices=VerifiedStatus.choices, default=VerifiedStatus.NEVER
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_commit = models.CharField(max_length=64, null=True, blank=True)
    verified_by = models.ForeignKey(
        'auth.User',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    #: os / arch / docker flavour at capture. A replay on a different machine warns loudly:
    #: lsof, pgrep and sed take different flags across platforms and arm64 images differ.
    verified_machine = models.JSONField(default=dict, blank=True)

    #: THE RUN, as opposed to what the run produced. A cloud capture is a celery task on
    #: another box; these five columns are how the web tier, the worker and the person all
    #: read the same answer to "is something happening".
    run_state = models.CharField(max_length=16, choices=RunState.choices, default=RunState.IDLE)
    #: 'manual' or 'auto', mirroring `running_origin` on the local plane. Empty when idle,
    #: never guessed: the local shape OMITS this key rather than emptying it, and the surface
    #: is written against that.
    run_origin = models.CharField(max_length=16, blank=True, default='')
    run_started_at = models.DateTimeField(null=True, blank=True)
    run_ended_at = models.DateTimeField(null=True, blank=True)
    #: The ONE sentence `last_attempt.reason` renders verbatim. Never a pointer to a
    #: transcript: a cloud run's frames go with the pipe they were written for.
    run_reason = models.TextField(blank=True, default='')
    #: Whether the last run ended against a wall a retry cannot move — today, the sandbox's
    #: egress allowlist. Its own column rather than a sixth `run_state`, so `last_attempt.state`
    #: stays inside the five words the surface already knows and the distinction rides one
    #: boolean on the frame.
    run_blocked = models.BooleanField(default=False)
    #: The run's own answer, whole: `blocked_by`, `why_partial`, `weak_check`, `invented`,
    #: `where_note`, and which credential paid (`project` or `box`). The first cut kept only
    #: the runbook and the plan, so a run that concluded "needs DATABASE_URL" was recorded as
    #: "varic only records a setup it has seen work" with a Try-again into the same wall.
    run_detail = models.JSONField(default=dict, blank=True)
    #: The only thing that can tell a live run from a dead worker. Set at claim, READ by the
    #: next claim and by every status read (`setup_store._sweep`): an expired lease on a
    #: `running` row means the worker died without releasing, and the row is failed on read.
    run_lease_expires_at = models.DateTimeField(null=True, blank=True)

    #: The model setup runs on for this project, picked in How to run (R732); '' = the project's
    #: AI, as `setup_models.models_for` resolves it. Setup only: the project's own model is
    #: `Project.model`. A column, not `run_detail`: Forget wipes that, and the pick outlives it.
    setup_model = models.CharField(max_length=200, blank=True, default='')

    #: Stamped because the classifier runs at capture AND at replay and must agree with itself.
    classifier_version = models.PositiveIntegerField(default=1)

    #: Real teammate runs, not the lab: [{user, at, result, first_failed_step}].
    replays = models.JSONField(default=list, blank=True)

    #: A capture proposed by someone who does not own the project. The owner blesses it; until
    #: then it is a proposal and `recipe` above is untouched. Null when there is none.
    proposed_recipe = models.JSONField(null=True, blank=True)
    proposed_by = models.ForeignKey(
        'auth.User',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )
    proposed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'project setup recipe'
        verbose_name_plural = 'project setup recipes'

    def __str__(self) -> str:
        return f'setup recipe for project {self.project_id} ({self.verified_status})'

    @property
    def is_verified(self) -> bool:
        return self.verified_status == self.VerifiedStatus.OK

    @property
    def has_proposal(self) -> bool:
        return self.proposed_recipe is not None
