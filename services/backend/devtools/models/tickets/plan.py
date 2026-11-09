from django.db import models

from core.models import TimestampedModel


class DevToolsPlan(TimestampedModel):
    """One plan document (CHAT_MODES_V1_PLAN §5–§7) — ROW-CANONICAL on the cloud plane.

    A plan is a LIVING DOCUMENT, not chat prose: the model writes the first draft, the pane
    is its editor, and Build seeds tickets from whatever bytes the human last saved.

    **NO FILE MATERIALIZATION, EVER, ON THIS PLANE.** The local plane writes
    `varic/plans/<date>-<slug>.md` into the customer's own repo because an external IDE edit
    there is visible to the next chat turn — that is the whole point of the file. The cloud
    has no such repo: the code lives only on the project's box, a read-only reference clone
    that no teammate, desktop or browser opens and that `sync` resets out from under itself.
    Writing a plan file into it would reach exactly zero humans while creating a second
    candidate for "the canonical bytes". So on cloud the ROW is the
    document, and `path` is permanently NULL.

    `path` exists here anyway, unused, because the two planes' plan shapes are ONE shape (§6:
    the local schema was authored as this model's mirror from day 0a) and one frontend serves
    both. A column the cloud never fills is cheaper than a response shape the pane has to
    branch on.

    COLLABORATION (§8) is why this plane has what the local one does not:

      * `revision` is a server-incremented INTEGER, and PUT carries `base_revision`. A stale
        save is a **409 carrying the current bytes + `updated_by`**, so the pane can say
        "Plan changed by X — reload" and rehydrate from the same response. There is NO force
        flag: overwriting a teammate's edit is authority nobody granted, and the fix for
        every conflict is the same reload.
      * `updated_by` is the human the 409 NAMES. Local is single-user and leaves it NULL.

    BUILD PROVENANCE (§7, council precondition #3) is the `built_*` triple. Build takes a
    CONDITIONAL stamp — `built_at` moves only while it is still NULL — so a second viewer's
    press 409s with the existing ticket ids instead of silently building the same plan twice.
    In that same atomic update it SNAPSHOTS the approved bytes into `built_content` at
    `built_revision`. The snapshot is the guard: the plan stays editable after Build (the
    tickets captured what they captured), so the runner must execute the bytes a human
    approved, not whatever the document has drifted to by the time a job is claimed. See
    `devtools/plans.py::stamp_built` and the claim path in `api.py`.
    """

    # The originating assistant MESSAGE id (1:1) — the same id the chat done-frame carries
    # and the transcript card holds, so the pane needs no second lookup table. Deliberately a
    # CharField rather than an FK to DevToolsMessage: it is the local plane's column type
    # exactly, and `conversation` below already provides the cascade that matters.
    message_id = models.CharField(max_length=64, primary_key=True)
    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='plans')
    # Deleting a conversation takes its plans with it — the cloud plan has no life outside
    # the chat that produced it (there is no file for the user to have kept).
    conversation = models.ForeignKey(
        'DevToolsConversation', on_delete=models.CASCADE, related_name='plans'
    )
    title = models.CharField(max_length=200, blank=True, default='')
    content = models.TextField(blank=True, default='')
    # Monotonic, server-incremented on every platform write. Never client-supplied.
    revision = models.IntegerField(default=1)
    # ALWAYS NULL on this plane — see the class docstring. Kept for shape parity only.
    path = models.CharField(max_length=500, null=True, blank=True, default=None)
    # Who saved last. This is what the 409 names; NULL until someone saves (the model's
    # first draft has no human author).
    updated_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    built_at = models.DateTimeField(null=True, blank=True)
    # The approved snapshot (§7). Frozen in the same atomic update that stamps built_at.
    built_content = models.TextField(blank=True, default='')
    built_revision = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ['created_at', 'message_id']

    def __str__(self):
        return f'Plan({self.message_id}: {self.title[:40]})'
