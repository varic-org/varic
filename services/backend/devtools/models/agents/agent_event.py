from django.db import models
from django.db.models import Q

from core.models import TimestampedModel


class AgentEvent(TimestampedModel):
    """One thing that happened that an agent may act on. Every source writes one row here
    (`agents_inbox.post`) and does nothing else; `agents_inbox.drain` turns rows into runs. A chat
    (`agent`, `session`) is one inbox: its events run in id order, one run at a time. A turn is one
    run; its events are what it answers."""

    class Source(models.TextChoices):
        APP = 'app', 'A person in the app'
        SLACK = 'slack', 'Slack'
        TEAMS = 'teams', 'Microsoft Teams'
        WEBHOOK = 'webhook', 'Webhook'
        SCHEDULE = 'schedule', 'A schedule or job came due'
        CHECK = 'check', "A job's check script ran"
        COMMAND = 'command', 'A background command ended'
        PROACTIVE = 'proactive', 'Proactive check'
        REVIEW = 'review', 'Memory review'
        APPROVAL = 'approval', 'An answer to a paused tool call'
        EXTENSION = 'extension', 'A build from the Chrome extension'

    class Status(models.TextChoices):
        RECEIVED = 'received', 'Received'  # nobody has said whom it is for yet
        PENDING = 'pending', 'Pending'  # for a chat; waits for that chat to be free
        RUNNING = 'running', 'Running'  # in `turn`'s run
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'
        DROPPED = 'dropped', 'Dropped'  # nothing to run: `error` says why

    #: Every move is one conditional UPDATE, so a second worker or a restart moves nothing twice.
    LEGAL_TRANSITIONS = {
        Status.RECEIVED: {Status.PENDING, Status.DROPPED, Status.FAILED},
        Status.PENDING: {Status.RUNNING, Status.CANCELLED, Status.FAILED},
        Status.RUNNING: {Status.DONE, Status.FAILED, Status.CANCELLED},
    }

    source = models.CharField(max_length=12, choices=Source.choices)
    #: The source's own id for it ('' when it has none): the dedupe. `agents_inbox_keys` spells it.
    key = models.CharField(max_length=200, blank=True, default='')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    agent = models.ForeignKey(
        'Agent', null=True, blank=True, on_delete=models.CASCADE, related_name='events'
    )
    session = models.PositiveIntegerField(null=True, blank=True)
    turn = models.ForeignKey(
        'AgentTurn', null=True, blank=True, on_delete=models.CASCADE, related_name='events'
    )
    trigger = models.ForeignKey(
        'AgentTrigger', null=True, blank=True, on_delete=models.SET_NULL, related_name='events'
    )
    sent_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    text = models.TextField(blank=True, default='')
    #: How its run is shaped (`agents_inbox.RUN_KEYS`), copied to the turn when a run takes it.
    run = models.JSONField(default=dict, blank=True)
    #: What the source said, parsed: Slack {team_id, channel, ts, thread_ts, user, text, dm, files,
    #: tagged, not_yours, where, tz, app {name, app_id, bot_id, user, heard_by} when another app
    #: posted it}; Teams {tenant, conversation, id, channel, user, name, text, dm, tagged, others};
    #: approval {id, decision, always}; check {job, script, ok, output}.
    payload = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default='')
    #: The lease of whoever works out whom a RECEIVED event is for (network, no transaction).
    claimed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['id']
        indexes = [
            models.Index(fields=['status', 'agent', 'session', 'id'], name='agentevent_inbox_idx')
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['source', 'key'], condition=~Q(key=''), name='agentevent_once'
            ),
            models.CheckConstraint(
                condition=Q(status__in=['received', 'dropped', 'failed'])
                | Q(agent__isnull=False, session__isnull=False),
                name='agentevent_addressed',
            ),
            # A waiting message taken back is cancelled with no turn, so `cancelled` is not here.
            models.CheckConstraint(
                condition=~Q(status__in=['running', 'done']) | Q(turn__isnull=False),
                name='agentevent_ran_in_a_turn',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.source} event {self.pk} ({self.status})'
