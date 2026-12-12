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

    `max_uses`/`uses`/`role` survive from the link design and are unused. Revoking sets
    `revoked` and keeps the row: it still counts toward its sender's daily limit, and a
    re-invite is always a NEW row, so a revoked link never comes back to life. The unused
    columns are left in place rather than migrated away because dropping columns is the
    one migration that cannot be undone cheaply, and a link mode may yet come back.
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

    class Gone(Exception):
        """The invite was revoked, spent or expired before it could be redeemed."""

    class Refused(Exception):
        """The invite cannot seat this user: they are suspended from its workspace."""

    def redeem(self, user) -> WorkspaceMembership:
        """Seat `user` and spend the invite. The one accept path for signup, the signed-in
        click and the invite page's join. Runs inside the caller's transaction and takes the
        invite's row lock, so two submits racing on one token seat one person and the
        loser gets `Gone` — never a 500.

        A seat that already exists is not overwritten: an active member keeps their role
        (the invite is simply spent), and a suspended one stays suspended — an invite is
        not a way around an admin's suspension, so that raises `Refused` and spends nothing.
        """
        from django.db import transaction
        from django.utils import timezone

        assert transaction.get_connection().in_atomic_block, 'redeem() needs a transaction'
        locked = WorkspaceInvite.objects.select_for_update().filter(pk=self.pk).first()
        if locked is None or not locked.is_usable():
            raise WorkspaceInvite.Gone()
        Status = WorkspaceMembership.Status
        m, created = WorkspaceMembership.objects.get_or_create(
            workspace_id=self.workspace_id,
            user=user,
            defaults={
                'role': WorkspaceMembership.Role.MEMBER,
                'status': Status.ACTIVE,
                'invited_by': self.created_by,
            },
        )
        if m.status == Status.SUSPENDED:
            raise WorkspaceInvite.Refused(
                'You are suspended from this workspace. Ask an admin to restore you.'
            )
        if not created and m.status != Status.ACTIVE:
            # INVITED or REQUESTED: grants nothing yet, so the invite is what completes it.
            m.status = Status.ACTIVE
            m.invited_by = self.created_by
            m.save(update_fields=['status', 'invited_by', 'updated_at'])
        self.accepted_at = locked.accepted_at = timezone.now()
        locked.save(update_fields=['accepted_at', 'updated_at'])
        return m

    def __str__(self):
        return f'invite to {self.workspace} ({self.token[:8]}…)'
