from django.db import models

from core.models import TimestampedModel

from .workspace_membership import WorkspaceMembership


class WorkspaceInvite(TimestampedModel):
    """An invitation to ONE person, at one address.

    Deliberately not a shareable link. A link anyone can forward is a standing grant:
    it needs a use cap, an expiry somebody has to pick a number for, revocation, and a
    story for the day it lands in a public channel. Binding the invitation to the
    address it was sent to deletes all of those questions — it cannot be redirected,
    and it is spent once.

    Keyed by EMAIL rather than by user: the whole point is inviting someone who does
    not have an account yet, and WorkspaceMembership needs a real User row.

    `max_uses`/`uses`/`role` survive from the link design and are unused. Left in place
    rather than migrated away because dropping columns is the one migration that cannot
    be undone cheaply, and a link mode may yet come back.
    """

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='invites')
    email = models.EmailField(db_index=True, default='')
    accepted_at = models.DateTimeField(null=True, blank=True)
    token = models.CharField(max_length=64, unique=True)
    created_by = models.ForeignKey(
        'auth.User',
        on_delete=models.SET_NULL,
        null=True,
        related_name='workspace_invites_created',
    )
    role = models.CharField(
        max_length=10,
        choices=WorkspaceMembership.Role.choices,
        default=WorkspaceMembership.Role.MEMBER,
    )
    expires_at = models.DateTimeField()
    max_uses = models.PositiveIntegerField(default=25)
    uses = models.PositiveIntegerField(default=0)
    revoked = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def is_usable(self) -> bool:
        from django.utils import timezone

        return not self.revoked and self.accepted_at is None and self.expires_at > timezone.now()

    def __str__(self):
        return f'invite to {self.workspace} ({self.token[:8]}…)'
