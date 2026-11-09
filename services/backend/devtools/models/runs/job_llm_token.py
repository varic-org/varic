from django.db import models

from core.models import TimestampedModel


class JobLlmToken(TimestampedModel):
    """The "key" a box job holds: good only at Varic's LLM proxy, only for its unit's life.

    The box never sees the project's model key. boxlink resolves this token, swaps the real
    key in upstream, and records what was spent. Stored as sha256; revoked when the unit ends
    (result or lost), expired after `llm_tokens.TTL` regardless, and bounded by a spend cap.

    A MEMBER pass (`kind='member'`) is the same thing for one person's local work on the
    desktop: no unit and no project, just `user` in `workspace`, spending its team keys.
    """

    class Kind(models.TextChoices):
        JOB = 'job'
        MEMBER = 'member'

    token_hash = models.CharField(max_length=64, unique=True)
    prefix = models.CharField(max_length=12)
    #: None for work with no project; `workspace` is set for every new row.
    project = models.ForeignKey(
        'Project', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    workspace = models.ForeignKey(
        'Workspace', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    #: None for a member pass, set for every job token.
    host_work = models.ForeignKey(
        'HostWork', null=True, blank=True, on_delete=models.CASCADE, related_name='llm_tokens'
    )
    #: The member a pass belongs to; None for a job token.
    user = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.JOB)
    #: Which `/llm/<vendor>/` paths this token opens.
    vendors = models.JSONField(default=list)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    spend_cap_usd = models.DecimalField(max_digits=12, decimal_places=6)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.prefix}… → {self.kind} {self.host_work_id or self.user_id}'


class LlmProxyUsage(TimestampedModel):
    """One call through the proxy: what it was, what came back, what it cost. Never a body."""

    token = models.ForeignKey(JobLlmToken, on_delete=models.CASCADE, related_name='usage')
    project = models.ForeignKey(
        'Project', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    workspace = models.ForeignKey(
        'Workspace', null=True, blank=True, on_delete=models.CASCADE, related_name='+'
    )
    host_work = models.ForeignKey(
        'HostWork', null=True, blank=True, on_delete=models.SET_NULL, related_name='llm_usage'
    )
    #: Who and what spent it, when known (an agent turn): recorded, never limited.
    user = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    agent = models.ForeignKey(
        'Agent', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    vendor = models.CharField(max_length=16)
    path = models.CharField(max_length=64)
    model = models.CharField(max_length=100, blank=True, default='')
    status = models.PositiveSmallIntegerField()
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cache_read_tokens = models.PositiveIntegerField(default=0)
    cache_write_tokens = models.PositiveIntegerField(default=0)
    #: NULL when the catalog has no price for the model -- unknown, never a confident zero.
    cost_usd = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    ms = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-created_at']
        # A member's cap reads one day of their calls in one workspace (`llm_tokens.counted`).
        indexes = [
            models.Index(fields=['user', 'workspace', 'created_at'], name='llmusage_member_day')
        ]
