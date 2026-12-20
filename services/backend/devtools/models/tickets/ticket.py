from django.db import models

from core.models import TimestampedModel


class DevToolsTicket(TimestampedModel):
    class Status(models.TextChoices):
        READY = 'ready', 'Ready'
        QUEUED = 'queued', 'Queued'
        IN_PROGRESS = 'in_progress', 'In Progress'
        DONE = 'done', 'Done'
        BLOCKED = 'blocked', 'Blocked'

    LEGAL_TRANSITIONS = {
        Status.READY: {Status.QUEUED, Status.IN_PROGRESS},
        Status.QUEUED: {Status.IN_PROGRESS, Status.READY},
        # IN_PROGRESS → QUEUED is the lease-expiry reaper's edge (tasks_runs.
        # reap_expired_runs): an executor that died mid-run puts the work back where
        # the claim endpoints (status='queued' only) actually pick it up again.
        Status.IN_PROGRESS: {Status.DONE, Status.BLOCKED, Status.READY, Status.QUEUED},
        Status.DONE: set(),  # terminal
        Status.BLOCKED: {Status.READY},
    }

    @classmethod
    def is_legal_transition(cls, from_status: str, to_status: str) -> bool:
        return to_status in cls.LEGAL_TRANSITIONS.get(from_status, set())

    # Structurally-unique display id: S{run_session.pk}-{seq:03d} (stream lane) or
    # G{project.pk}-{seq:03d} (General lane). Allocated by api._allocate_ticket_id
    # off the lane's counter row.
    id = models.CharField(max_length=20, primary_key=True)
    agent = models.CharField(max_length=50, blank=True, default='')
    # Computed, persisted, non-authoritative: the runner buckets the run's touched
    # paths by top-level monorepo dir and stamps this at completion (§2.3). Never
    # typed by a human, never a filter, never branched on beyond recall tagging.
    domain_tag = models.CharField(max_length=30, blank=True, default='')
    type = models.CharField(max_length=20)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.READY,
    )
    started_at = models.DateTimeField(null=True, blank=True)
    prerequisites = models.JSONField(default=list)
    what_to_do = models.TextField()
    acceptance_criteria = models.JSONField(default=list)
    notes = models.TextField(blank=True)
    conversation_id = models.CharField(max_length=36, null=True, blank=True)
    runner_branch = models.CharField(max_length=200, blank=True, default='')
    # Latest runner-run cost observability (stamped by the runner on completion).
    last_cost_usd = models.FloatField(null=True, blank=True)
    last_turns = models.IntegerField(null=True, blank=True)
    last_run_note = models.CharField(max_length=600, blank=True, default='')
    # Why no reviewer reached a verdict on the run that finished this ticket ('' = it was
    # reviewed, or nothing was said). Stamped by the runner on the PATCH that moves it to
    # done; a review is advisory, so the ticket is delivered either way.
    review_note = models.CharField(max_length=600, blank=True, default='', db_default='')
    # Why a queued ticket is not being claimed ('' = it is claimable): the workspace requires
    # an issue key its names would lack (`issue_key_rule.claimable`). Before any model runs.
    held_reason = models.CharField(max_length=300, blank=True, default='', db_default='')
    owner = models.ForeignKey(
        'auth.User',
        on_delete=models.CASCADE,
        related_name='owned_tickets',
    )
    # Who pressed Run, for the pull request's description (`devtools/requester.py`). NULL =
    # nobody did (a workflow queued it). `owner` is the project's, not the person's.
    requested_by = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    project = models.ForeignKey(
        'Project',
        on_delete=models.CASCADE,
        related_name='tickets',
    )
    # Streams (Sprint 1): the durable Stream (a RunSession with auto_close=False) this
    # ticket belongs to. NULL = General / unassigned. SOURCE OF TRUTH at claim time —
    # the runner session is selected by ticket.stream, never "newest active".
    #
    stream = models.ForeignKey(
        'RunSession',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='tickets',
    )
    # Build provenance (CHAT_MODES_V1_PLAN §7), mirroring the local plane's tickets.plan_id /
    # tickets.built_from_revision columns. `plan_id` is the plan's originating assistant
    # MESSAGE id (a DevToolsPlan pk, deliberately not an FK: a plan row deleted with its
    # conversation must not cascade away finished tickets, and provenance that vanishes is
    # not provenance). `built_from_revision` is the plan revision the human actually
    # approved. The PAIR is the claim-time check — a plan_id alone would point at bytes that
    # have since moved. '' / NULL = an ordinary chat-extracted ticket, byte-identical to
    # before plans existed.
    plan_id = models.CharField(max_length=64, blank=True, default='')
    built_from_revision = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ['id']
        verbose_name_plural = 'tickets'

    def __str__(self):
        return self.id
