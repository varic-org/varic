from django.db import models


class AgentTurn(models.Model):
    """One run of an agent and what came of it; its `events` are the messages it answers. Only
    `agents_inbox` makes one, when its chat (`session`) is free: what waits is an event, never a
    turn. `queued` means it waits for a box slot."""

    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    agent = models.ForeignKey('Agent', on_delete=models.CASCADE, related_name='turns')
    session = models.PositiveIntegerField()
    source = models.CharField(max_length=20, default='ui')
    #: The person who sent it; NULL when nobody did (a trigger, a schedule). Usage is per person.
    sent_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    prompt = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    final_text = models.TextField(blank=True, default='')
    error = models.TextField(null=True, blank=True)
    #: The model / effort / tools this turn ran with (the message box sets them per chat).
    settings = models.JSONField(default=dict, blank=True)
    #: Tokens used: {input, cached, output, cost?}; `input` includes `cached`.
    usage = models.JSONField(default=dict, blank=True)
    #: A chat-built workstream's saved step (`workstream_chat`): {before, after, files: [{path,
    #: binary, additions, deletions, patch, cut}], additions, deletions, reverts?, reverted_by?};
    #: {} when the turn changed no files.
    checkpoint = models.JSONField(default=dict, blank=True)
    #: The message the model is writing, before it is a step.
    live = models.TextField(blank=True, default='')
    #: The box work running it. SET_NULL: the turn outlives the queue's row.
    work = models.ForeignKey(
        'HostWork', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    #: What started it when nobody did: a schedule or a webhook, and how that reads.
    trigger = models.ForeignKey(
        'AgentTrigger', null=True, blank=True, on_delete=models.SET_NULL, related_name='turns'
    )
    origin = models.CharField(max_length=200, blank=True, default='')
    #: Where to post the answer: a Slack thread {project_id, channel, thread_ts}, or {}.
    reply_to = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    #: Its source calls (`agents_sources_call`): what the guard remembers of them, their count too
    #: (`agents_sources_guard`), and when the one running now began (None: none is running).
    source_guard = models.JSONField(default=dict, blank=True)
    source_busy_at = models.DateTimeField(null=True, blank=True)
    #: Every connection id it dialled, stamped before the dial: who may see what came of it.
    used_sources = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['id']
        indexes = [
            models.Index(fields=['agent', 'session', 'id'], name='agentturn_chat_idx'),
            # The one source call running on this server (`agents_sources_call`): few rows.
            models.Index(
                fields=['source_busy_at'],
                condition=models.Q(source_busy_at__isnull=False),
                name='agentturn_source_busy_idx',
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['agent', 'session'],
                condition=models.Q(status__in=['queued', 'running']),
                name='one_active_turn_per_chat',
            )
        ]

    def __str__(self) -> str:
        return f'turn {self.pk} of agent {self.agent_id} ({self.status})'

    @property
    def quiet(self) -> bool:
        """It posts nothing in its Slack thread: its trigger, or the job it runs, works quietly."""
        job = self.settings.get('job') or {}
        return bool(self.settings.get('quiet') or job.get('quiet'))

    @property
    def waiting(self) -> bool:
        """Running, and paused on an approval nobody has answered."""
        if self.status != self.Status.RUNNING:
            return False
        rows = self.steps.filter(kind__in=['approval', 'approval_result'])
        ids = {'approval': set(), 'approval_result': set()}
        for kind, payload in rows.values_list('kind', 'payload'):
            ids[kind].add(payload.get('id'))
        return bool(ids['approval'] - ids['approval_result'])
