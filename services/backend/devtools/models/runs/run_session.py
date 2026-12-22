from django.db import models

from core.models import TimestampedModel


class RunSession(TimestampedModel):
    """One contiguous drain of a project's queue (one 'run all', spanning all of its
    dependency levels). Every Run/RunJob in the drain shares a single base branch, so a
    dependent ticket branches off code that already contains its prerequisites' work —
    no per-level branch-off-main, no git archaeology. One base branch ⇒ one PR per run."""

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        CLOSED = 'closed', 'Closed'

    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='run_sessions')
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='run_sessions')
    # Streams (Sprint 1): user-given Stream name. Blank = a legacy/General auto-drain session.
    name = models.CharField(max_length=200, blank=True, default='')
    base_branch = models.CharField(max_length=200, blank=True, default='')
    # The branch this workstream's pull request goes into. Blank ⇒ the project's default
    # branch. Chosen once at creation.
    target_branch = models.CharField(max_length=200, blank=True, default='')
    # FB-27/FB-30: True ⇒ `base_branch` is a branch the USER already owns, not a varic-minted
    # `runner/stream-<id>`. It changes what the runner is allowed to do with that ref: attach a
    # worktree WITHOUT `-B` (which would rewind the branch to the fork base), never rebase it,
    # and deliver by pull request instead of fast-forwarding the target onto it. A runner that
    # does not advertise the `user-branch` capability is never handed work for such a stream —
    # see next_job_v2.
    user_owned_branch = models.BooleanField(default=False)
    # Per-session delivery override (pr|branch); '' ⇒ inherit the project default. Set by a
    # workflow launch_run node so a coding-agent node's delivery wins over the project setting
    # (R11). next_job_v2 prefers this over project.delivery_mode when stamping the Run.
    delivery_mode = models.CharField(max_length=20, blank=True, default='')
    # Per-session delivery BASE (R11 branch-fidelity): the branch a coding-agent node forks off
    # (branch mode) / opens its PR into (pr mode). '' ⇒ the project default branch. Distinct from
    # base_branch, which is the (cleanly-named) WORK branch. Passed to the runner via the claim.
    delivery_base_branch = models.CharField(max_length=200, blank=True, default='')
    # Per-session harness override: set by a workflow launch_run node so a coding node's
    # model bundle wins over the project harness (mirrors delivery_mode above). null ⇒
    # inherit the project default at claim time. SET_NULL (not RESTRICT like Project.harness)
    # because sessions are ephemeral audit rows and must never block deleting a harness.
    harness = models.ForeignKey(
        'DevToolsHarness',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='run_sessions',
    )
    #: Built by chatting (`workstream_chat`): the chat of the project's builder agent that is
    #: this workstream. None = a session a ticket run made.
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
    # A durable Stream sets auto_close=False so it survives queue-drain — it stays ACTIVE
    # across dependency levels and across drains until archived. General/legacy drains keep
    # auto_close=True and close when the queue empties.
    auto_close = models.BooleanField(default=True)
    # Stream-lane ticket counter (§2.1). THIS ROW IS THE ALLOCATION LOCK: an allocator
    # select_for_update()s the session, bumps this, and mints S{session.pk}-{seq:03d}.
    # RunSession.pk is a global BigAuto, so no two lanes ever share a prefix.
    ticket_seq = models.PositiveIntegerField(default=0)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'run sessions'
        constraints = [
            # Two sessions never share one varic-minted branch: the runner force-moves that
            # ref and the pull request is found by its bare name. Partial: a session is
            # blank until its branch is stamped, and a branch the user nominated is theirs.
            models.UniqueConstraint(
                fields=['project', 'base_branch'],
                condition=models.Q(user_owned_branch=False) & ~models.Q(base_branch=''),
                name='devtools_runsession_unique_minted_branch',
            )
        ]

    def __str__(self):
        return f'RunSession {self.pk} [{self.status}] {self.base_branch}'
