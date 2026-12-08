from django.db import models

from core.models import TimestampedModel


class HostWork(TimestampedModel):
    """ONE UNIT OF WORK a box claims, runs and reports. The worktree is the unit.

    It is a table of its own rather than more columns on `ProjectSetupRecipe` for a reason
    that is cheap today and expensive later: the recipe is a `OneToOneField` on Project, so
    it can hold exactly one run per project forever. `worker-architecture-plan.md` §5 makes
    the WORKTREE the unit of work — its own workspace, its own container, its own port, its
    own lease, its own frame stream — and N of them for one repo is the shape Phase 2 needs.
    A per-project row cannot express that, and discovering it later means re-deriving the
    in-flight accounting inside the claim's advisory lock, which is precisely where a
    double-claim race lives.

    Phase 1 ships SERIAL (`WorkerHost.max_concurrent` defaults to 1). Nothing here spells 1.

    `kind` is a string and not a column per kind: 'builds' and 'agents' are coming and must
    not each cost a migration. It is matched against the box's own `work_kinds` list.
    """

    class Kind(models.TextChoices):
        SETUP = 'setup', 'Work out how to run this project'
        TICKETS = 'tickets', 'Work the queued tickets'
        RULEBOOK_SCAN = 'rulebook_scan', "Learn this repo's conventions"
        #: A move's two halves (`box_move`): copy the code onto the new box, then remove it
        #: from the old one. Both are pinned to one box (`pinned_to`).
        CLONE = 'clone', 'Copy the code onto a worker'
        PURGE = 'purge', 'Remove the code from a worker'
        #: One agent turn (`devtools/agents.py`). Many run at once — one per chat — so they are
        #: outside the one-active-unit rule below.
        AGENTS = 'agents', 'Run an agent turn'
        #: A job's check script (`agents_jobs`), on the box host. Many at once, like agents.
        CHECK = 'check', "Run a job's check script"

    class State(models.TextChoices):
        """QUEUED is a state a box has never seen, and it is the one that has to be able to
        SAY so. `reclaim_stale_scans` could only ever rescue a row that had been claimed, so
        two live cloud projects sat at `pending` for two days saying "Rescanning…". A queued
        unit with no live box is named here (`error_kind='no_host'`) and stays queued — a box
        coming online tomorrow should still pick it up."""

        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'

    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.SETUP)
    #: None for work with no project (an agent with none): it is pinned to its box
    #: (`pinned_to`) and only a box that says `projectless` is handed it (`execution`).
    project = models.ForeignKey(
        'Project', null=True, blank=True, on_delete=models.CASCADE, related_name='host_work'
    )
    #: The tenant, set at every enqueue so the claim can scope on one column. Nullable only for
    #: rows from before it was filled in.
    workspace = models.ForeignKey(
        'Workspace', null=True, blank=True, on_delete=models.CASCADE, related_name='host_work'
    )
    #: 1 for a fresh unit; a unit re-queued after its box vanished carries the next number.
    attempt = models.PositiveSmallIntegerField(default=1)
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUEUED)
    #: The box holding it. SET_NULL rather than CASCADE: deleting a box must not delete the
    #: record of what it was doing when it went away.
    host = models.ForeignKey(
        'WorkerHost', null=True, blank=True, on_delete=models.SET_NULL, related_name='work'
    )

    #: Set only for a unit that must run on ONE box whatever `project.box` says: a move's
    #: clone (the new box, before the switch) and its purge (the old box, after it), and work
    #: with no project (the agent's box). Every other unit follows `project.box` at claim
    #: time, which is how queued work moves.
    pinned_to = models.ForeignKey(
        'WorkerHost', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    ref = models.CharField(max_length=200, blank=True, default='')
    image = models.CharField(max_length=200, blank=True, default='')

    claimed_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    #: The ONLY thing that can tell a live run from a dead box. Extended by every progress
    #: post (H4), read by the sweeper. An expired lease is `failed: host_lost`, never a
    #: spinner — this codebase has shipped the spinner-forever failure twice.
    lease_expires_at = models.DateTimeField(null=True, blank=True)

    #: Monotonic per work id. The server DROPS `seq <= frame_seq`, so a box retrying after a
    #: network blip is idempotent rather than duplicating its own transcript.
    frame_seq = models.PositiveIntegerField(default=0)
    #: A BOUNDED tail. The full log goes in `result`; this is what a live surface reads.
    frames = models.JSONField(default=list, blank=True)
    phase = models.CharField(max_length=40, blank=True, default='')
    #: Recorded even though Phase 1 publishes no port and runs its end check INSIDE the
    #: container. One column now, and the day per-stream visibility arrives the port is
    #: already known and stable.
    port = models.PositiveIntegerField(null=True, blank=True)
    #: Carried on H4's response. A setup unit's box turns it into the agent's cancel Event,
    #: which refuses every further shell call -- the laptop's Stop, at the same boundary.
    cancel_requested = models.BooleanField(default=False)
    #: What the person said to THIS run: `note` (the composer) and `approve` (the commands
    #: they said yes to). Served on the claim; a setup box hands both to the agent.
    params = models.JSONField(default=dict, blank=True)
    #: What the person said to the LIVE run since: `{id, kind: say|answer, ...}`, delivered on
    #: H4's answer until the box acks it (`inbox_acked`, the highest id it has). At least
    #: once; the box drops an id it has already had.
    inbox = models.JSONField(default=list, blank=True)
    inbox_acked = models.PositiveIntegerField(default=0)
    #: Setup: what the run is doing right now (`setup_engine.live.snapshot`), the latest the box
    #: posted, with the server's `at`. Not a frame: the tail evicts frames, and only the
    #: newest snapshot means anything (R733).
    live_status = models.JSONField(default=dict, blank=True)

    #: WHY, in a word a surface can branch on: 'host_lost', 'no_host', 'no_credential'.
    #: Separate from `reason`, which is the sentence a person reads.
    error_kind = models.CharField(max_length=40, blank=True, default='')
    reason = models.TextField(blank=True, default='')
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['id']
        indexes = [
            # The claim's own query: oldest queued unit of an accepted kind. Without this it
            # is a sequential scan on every 5s poll of every box.
            models.Index(fields=['state', 'kind', 'id'], name='hostwork_claim_idx'),
            models.Index(fields=['workspace', 'state', 'kind', 'id'], name='hostwork_ws_claim_idx'),
        ]
        constraints = [
            # A second press, a double poll, a retry racing a reclaim: one active unit per
            # project and kind, decided by the database rather than by a read that can lose.
            models.UniqueConstraint(
                fields=['project', 'kind'],
                condition=models.Q(state__in=['queued', 'running'])
                & ~models.Q(kind__in=['clone', 'purge', 'agents', 'check']),
                name='one_active_unit_per_project_kind',
            ),
            # A move's halves are per BOX: a purge waiting on a dead box must not swallow the
            # next move's purge of another box, which left code behind silently (real box,
            # 2026-09-27).
            models.UniqueConstraint(
                fields=['project', 'kind', 'pinned_to'],
                condition=models.Q(state__in=['queued', 'running'], kind__in=['clone', 'purge']),
                name='one_active_move_unit_per_project_box',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.kind} #{self.pk} for project {self.project_id} ({self.state})'
