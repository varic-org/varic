from django.db import models

from core.models import TimestampedModel


class ExtensionBuild(TimestampedModel):
    """One submitted evidence packet, stored VERBATIM (plan §8.5).

    "Log every packet and every agent verdict from day one … the cheapest decision in
    the doc and the one most likely to be skipped." `packet` is the bytes the extension
    sent, unmodified — not a projection of the fields today's code happens to read. The
    columns beside it are DENORMALIZATIONS for querying (which origin, which client
    build, which project), never the record: when they disagree with `packet`, `packet`
    is right and the column is a bug.

    Storing the packet whole is also what makes the closed-envelope/open-payload
    contract real. A mode the backend has never heard of is persisted in full and can be
    resolved by a backend deployed weeks later, with no Chrome Web Store release in
    between — which is the entire point of the shape (memo §1.1).
    """

    class Status(models.TextChoices):
        ACCEPTED = 'accepted', 'Accepted'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Done'
        FAILED = 'failed', 'Failed'

    project = models.ForeignKey(
        'Project', on_delete=models.CASCADE, related_name='extension_builds'
    )
    # The human who pressed Build, via ExtensionToken.user. SET_NULL so deleting an
    # account does not erase the corpus the resolver is trained and measured on.
    created_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    # Client-generated (`bld_01J8XW…`), echoed back on the 202 and used by the poll URL.
    build_id = models.CharField(max_length=64)
    # Generated ONCE when the designer presses Build, not per HTTP attempt — a key that
    # changes per attempt makes retries mint duplicate builds, which is the failure this
    # column exists to stop (memo §2.2).
    idempotency_key = models.CharField(max_length=128)
    origin = models.CharField(max_length=500)
    page_url = models.TextField(blank=True, default='')
    page_path = models.CharField(max_length=500, blank=True, default='')
    # Behavior keys off envelope; per-build bug workarounds key off client. Two numbers
    # on purpose — conflating them leaves you unable to work around one broken build.
    schema_envelope = models.IntegerField(default=1)
    schema_client = models.CharField(max_length=40, blank=True, default='')
    packet = models.JSONField(default=dict)
    packet_bytes = models.IntegerField(default=0)
    # What the 202 told the client. Persisted so "why did my build warn?" is answerable
    # after the fact, and so the version-distribution view (§5.1) has a source.
    warnings = models.JSONField(default=list)
    # [{route_id, path, entry_ids}] — the work items the resolver will consume. v1 is
    # always exactly one (plan §7: the engine has no fan-in).
    routes = models.JSONField(default=list)
    # THE BRANCH THE RESOLVER ACTUALLY SEARCHED, resolved once by `extension_arc.resolve_step`
    # and persisted because `extension_pr.compose` composes from PERSISTED STATE ONLY — an
    # answer arriving three hours later must regenerate the same body. It cannot be derived
    # afterwards: a workflow step may pin a branch in its own settings, which live nowhere on
    # this row, and `site.branch` is the branch that was ASKED FOR, which is a different fact
    # and is often a placeholder the client never chose. Blank means the build never got as
    # far as resolving, and the body says so rather than naming a branch nobody read.
    searched_branch = models.CharField(max_length=200, blank=True, default='')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACCEPTED)
    # OQ-5: one Build = one STREAM. A stream (RunSession, auto_close=False) is already one
    # branch with one reused PR, which is exactly the shape plan §8.3 describes — confident
    # marks open it, later answers amend it. No new concept was invented for this.
    stream = models.ForeignKey(
        'RunSession', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    # THE AUDIT SURFACE (memo §3.3): there is no automated verification on the cloud plane,
    # so this text is the only thing standing between a wrong edit and a merge. Composed
    # here and persisted, because a body that lives only in whatever the runner happened to
    # push is a body nobody can re-read after the fact. See extension_pr.py for what it
    # must always name. Shipped to the runner on the claim (`NextJobOut.audit_body`), which
    # appends it — sanitized and capped — under its own ticket bullets in the GitHub PR.
    pr_body = models.TextField(blank=True, default='')
    # Why a build ended without opening anything. Plain language, shown on the poll — a
    # designer whose Build did nothing must never have to ask a developer why.
    failure_reason = models.TextField(blank=True, default='')
    #: The Extension builder's run of this build (`extension/agent.py`): its chat is where the
    #: work can be read and continued.
    agent_turn = models.ForeignKey(
        'AgentTurn', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    #: The pull request the agent opened for it; '' until it has.
    pr_url = models.CharField(max_length=500, blank=True, default='')
    # In-flight CAS lease on the enqueue step, exactly the discipline
    # devtools/preview/__init__.py::seed_build uses: claim by conditional UPDATE, re-assert under
    # the row lock, clear in `finally`. A lease older than the timeout is reclaimed, so a
    # worker that died mid-enqueue does not park the build forever.
    enqueue_started_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            # Per PROJECT, not global: two projects legitimately have their own id spaces,
            # and the resolution is by (project, key) because the project is resolved from
            # the origin before this is ever consulted.
            models.UniqueConstraint(
                fields=['project', 'idempotency_key'], name='one_extension_build_per_key'
            ),
            models.UniqueConstraint(
                fields=['project', 'build_id'], name='one_extension_build_per_build_id'
            ),
        ]
        indexes = [
            # The daily-ceiling count (OQ-7: 20 agent runs per project per day) runs on
            # every submit and is a range scan over exactly these two columns.
            models.Index(fields=['project', 'created_at'], name='extbuild_project_created_idx'),
        ]

    def __str__(self):
        return f'{self.build_id} ({self.origin})'
