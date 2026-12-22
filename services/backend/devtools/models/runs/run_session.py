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

    class MergeState(models.TextChoices):
        IDLE = 'idle', 'Idle'  # nothing pending
        SYNCING = 'syncing', 'Syncing'  # runner is rebasing onto main + re-validating
        CONFLICT = 'conflict', 'Conflict'  # irreducible overlap — needs the user's choice
        SHIPPING = 'shipping', 'Shipping'  # runner is merging the stream into its target branch
        # runner is pushing the branch and opening its pull request again, after a run's
        # own delivery was refused (`devtools/api/delivery.py`). No model runs.
        DELIVERING = 'delivering', 'Delivering'
        SHIPPED = 'shipped', 'Shipped'  # merged into the default branch (main)
        # Terminal state for a stream whose target is a NON-default branch X: its work was
        # fast-forwarded into X, NOT into main. Deliberately distinct from SHIPPED so a
        # branch-ship never reads as "in main" — the X→main step is the user's (FB-3).
        SHIPPED_TO_BRANCH = 'shipped_to_branch', 'Shipped to branch'

    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='run_sessions')
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='run_sessions')
    # Streams (Sprint 1): user-given Stream name. Blank = a legacy/General auto-drain session.
    name = models.CharField(max_length=200, blank=True, default='')
    base_branch = models.CharField(max_length=200, blank=True, default='')
    # FB-3: the branch this stream Syncs onto and Ships into. Blank ⇒ the project's default
    # branch (backward-compatible: every existing stream keeps main-only behavior). Chosen ONCE
    # at creation and then immutable ("empty-stream only").
    target_branch = models.CharField(max_length=200, blank=True, default='')
    # FB-27/FB-30: True ⇒ `base_branch` is a branch the USER already owns, not a varic-minted
    # `runner/stream-<id>`. It changes what the runner is allowed to do with that ref: attach a
    # worktree WITHOUT `-B` (which would rewind the branch to the fork base), never rebase it,
    # and deliver by pull request instead of fast-forwarding the target onto it. A runner that
    # does not advertise the `user-branch` capability is never handed work for such a stream —
    # see next_job_v2. FB-27 Phase 4: no longer creation-only — a project owner can ADOPT a
    # branch varic minted (api_streams_adopt.py), which is what makes the branch collaborative
    # rather than varic's for its whole life.
    user_owned_branch = models.BooleanField(default=False)
    # FB-27 Phase 4: WHEN the user adopted this branch, and therefore that VARIC MINTED IT.
    # Provenance, not a second source of truth — `user_owned_branch` alone still decides what
    # the runner does. Two questions need this fact and neither can be answered from the flag:
    #   * whether the ownership is REVERSIBLE. Handing a branch back means varic resumes
    #     `worktree add -B` on it, so it is only ever offered for a ref varic created; a branch
    #     the user nominated at creation is theirs and stays theirs.
    #   * whether a NEW stream may nominate this branch name. The `_normalize_work_branch`
    #     collision lookup refuses "a branch varic already minted for this project", and
    #     adoption must not quietly vacate that refusal — the pull-request dedupe it also
    #     guards is unaffected by who owns the ref.
    # NULL ⇒ never adopted, which is every row that predates this field.
    branch_adopted_at = models.DateTimeField(null=True, blank=True)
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
    #: this workstream. None = built from tickets.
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
    #: How the chat asks before a step: ask, auto or all. '' = built from tickets.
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
    # Streams merge-queue (Sprint 2). merge_state drives the Sync/Ship UI; the runner
    # transitions it via the merge-op lifecycle (next-merge-op / merge-op-result).
    merge_state = models.CharField(
        max_length=20, choices=MergeState.choices, default=MergeState.IDLE
    )
    behind_count = models.IntegerField(default=0)  # changes on main since last sync
    last_main_sha = models.CharField(
        max_length=64, blank=True, default=''
    )  # main SHA last synced/shipped onto
    conflict_detail = models.TextField(blank=True, default='')  # plain-language overlap description
    conflict_options = models.JSONField(default=list)  # plain-language choices for the user
    conflict_choice = models.CharField(
        max_length=300, blank=True, default=''
    )  # the option the user picked
    merge_note = models.TextField(
        blank=True, default=''
    )  # plain-language reason a merge-op didn't complete (e.g. failed ship: dirty tree) — surfaced so a refusal is never silent
    merge_lease_expires_at = models.DateTimeField(
        null=True, blank=True
    )  # runner claim lease for a merge-op
    # Push under a different name (`api/deliver_as.py`): while a `deliver` op is queued,
    # the branch name GitHub gets instead of `base_branch` ('' = the same name), and the
    # naming pattern saved to the project only if that push succeeds.
    deliver_as = models.CharField(max_length=200, blank=True, default='')
    deliver_as_template = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'run sessions'
        constraints = [
            # TWO SESSIONS MUST NEVER SHARE ONE VARIC-MINTED BRANCH. Everything downstream
            # treats the name as an identity: `attach.py` runs `git worktree add -B`, which
            # FORCE-MOVES the ref on a throwaway clone with no reflog the user can reach,
            # and `delivery.py` / `mergecell.py` find the pull request by bare name. The
            # mint asks `_branch_taken` first, but a read-then-write across gunicorn workers
            # and celery is a race; this is what makes losing it a 500 instead of silent
            # commit loss.
            #
            # PARTIAL, on two conditions, and both are load-bearing:
            #   * `base_branch != ''` — a session is created blank and stamped a moment
            #     later (the mint needs the row id), so blank is the normal transient state
            #     and every unstamped session would otherwise collide with every other.
            #   * `user_owned_branch=False` — a branch the USER nominated is theirs, and two
            #     streams pointing at one of their branches is a weaker hazard that predates
            #     this constraint (no `-B`, so no rewind). Including them would also make
            #     this migration fail on existing data instead of protecting anything.
            # Adoption flips the flag on a varic-minted ref and so drops that row out of the
            # index; the collision refusal it would otherwise vacate is held by
            # `branch_adopted_at` in `_varic_minted_here`, which is where it belongs.
            models.UniqueConstraint(
                fields=['project', 'base_branch'],
                condition=models.Q(user_owned_branch=False) & ~models.Q(base_branch=''),
                name='devtools_runsession_unique_minted_branch',
            )
        ]

    def __str__(self):
        return f'RunSession {self.pk} [{self.status}] {self.base_branch}'
