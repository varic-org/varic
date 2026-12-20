from django.db import models

from core.models import TimestampedModel


class WorkspaceMembership(TimestampedModel):
    """One person's place in a workspace.

    Consent is preserved verbatim from the Team model it replaces — a row someone
    else created grants NOTHING until the subject acts — but the workspace model
    adds a second direction. #351 only had push (an admin invites, you accept).
    Join-by-search is pull: you ask, an admin approves. Hence REQUESTED, which is
    the mirror image of INVITED: same inactive row, opposite party owes the click.

    Only ACTIVE grants access. Every access query filters on it.
    """

    class Role(models.TextChoices):
        OWNER = 'owner', 'Owner'
        ADMIN = 'admin', 'Admin'
        MEMBER = 'member', 'Member'

    class Status(models.TextChoices):
        INVITED = 'invited', 'Invited'  # we asked them — they accept
        REQUESTED = 'requested', 'Requested'  # they asked us — an admin approves
        ACTIVE = 'active', 'Active'
        # Access revoked, row kept. Cheap to add because every access check filters
        # `== ACTIVE` rather than `!= removed`, so a new status is denied everywhere
        # with no filter site to remember — and it takes effect on the next request,
        # since membership is re-checked per write rather than cached in the session.
        SUSPENDED = 'suspended', 'Suspended'

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(
        'auth.User',
        on_delete=models.CASCADE,
        related_name='workspace_memberships',
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.INVITED)
    invited_by = models.ForeignKey(
        'auth.User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='workspace_invites_sent',
    )
    # When this person last opened the workspace: a new session (the app restarting, signing in
    # again) opens the one opened last (`api._implicit_membership`).
    last_active_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['workspace_id', 'created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'user'], name='unique_workspace_membership'
            ),
        ]

    def __str__(self):
        return f'{self.user} in {self.workspace} ({self.role}, {self.status})'
