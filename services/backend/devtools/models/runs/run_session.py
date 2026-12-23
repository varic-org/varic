from django.db import models

from core.models import TimestampedModel


class RunSession(TimestampedModel):
    """A workstream: one line of work on one branch, built by chatting (`workstream_chat`),
    with one pull request."""

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        CLOSED = 'closed', 'Closed'

    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='run_sessions')
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='run_sessions')
    # The name its owner gave it.
    name = models.CharField(max_length=200, blank=True, default='')
    base_branch = models.CharField(max_length=200, blank=True, default='')
    # The branch this workstream's pull request goes into. Blank ⇒ the project's default
    # branch. Chosen once at creation.
    target_branch = models.CharField(max_length=200, blank=True, default='')
    # `base_branch` is a branch the USER already owns, not one varic minted: it is never
    # reset or renamed.
    user_owned_branch = models.BooleanField(default=False)
    #: Built by chatting (`workstream_chat`): the chat of the project's builder agent that is
    #: this workstream. None until its first message.
    build_session = models.PositiveIntegerField(null=True, blank=True)
    #: The commit Ship last put on the workstream's branch, and when. '' = never shipped.
    shipped_sha = models.CharField(max_length=40, blank=True, default='')
    shipped_at = models.DateTimeField(null=True, blank=True)
    #: The pull request Ship opened for the workstream's branch. '' = none (no GitHub).
    pr_url = models.CharField(max_length=500, blank=True, default='')
    #: All the chat changed, from the commit it started on to its last saved step, as the box
    #: sent it: {before, after, files: [{path, binary, additions, deletions, patch, cut}],
    #: additions, deletions}. {} before the first step.
    build_changes = models.JSONField(default=dict, blank=True)
    #: How the chat asks before a step: ask, auto or all. '' = not chat-built.
    build_approvals = models.CharField(max_length=10, blank=True, default='')
    #: Why the last Revert or Ship did not happen, as a sentence. '' = it did, or none ran.
    build_error = models.CharField(max_length=500, blank=True, default='')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'run sessions'
        constraints = [
            # Two workstreams never share one varic-minted branch: the pull request is found
            # by its bare name. Partial: a session is
            # blank until its branch is stamped, and a branch the user nominated is theirs.
            models.UniqueConstraint(
                fields=['project', 'base_branch'],
                condition=models.Q(user_owned_branch=False) & ~models.Q(base_branch=''),
                name='devtools_runsession_unique_minted_branch',
            )
        ]

    def __str__(self):
        return f'RunSession {self.pk} [{self.status}] {self.base_branch}'
