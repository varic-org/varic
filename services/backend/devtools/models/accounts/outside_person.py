from django.db import models
from django.db.models.functions import Lower
from django.db.models.signals import post_save
from django.dispatch import receiver

from core.models import TimestampedModel

from .email_verification import EmailVerification
from .workspace_membership import WorkspaceMembership


class OutsidePerson(TimestampedModel):
    """Someone who asked an agent through a channel (Slack, Teams, GitHub, a webhook), as that
    channel names them. `vouched`: the channel itself proves who they are; only then may they be
    linked to a member by email. An admin's link or unlink (`linked_how` admin) is never undone
    by matching."""

    class LinkedHow(models.TextChoices):
        NONE = '', 'Not linked'
        AUTO = 'auto', 'Matched by email'
        ADMIN = 'admin', 'By an admin'

    workspace = models.ForeignKey(
        'Workspace', on_delete=models.CASCADE, related_name='outside_people'
    )
    via = models.CharField(max_length=20)
    ref = models.CharField(max_length=64)
    name = models.CharField(max_length=200, blank=True, default='')
    email = models.CharField(max_length=254, blank=True, default='')
    vouched = models.BooleanField(default=False)
    user = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    linked_how = models.CharField(
        max_length=5, choices=LinkedHow.choices, blank=True, default=LinkedHow.NONE
    )
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField()
    #: When they were last told they can't ask (`outside_access`), by thread hash: the last hour's.
    told = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-last_seen']
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'via', 'ref'], name='outsideperson_workspace_via_ref'
            ),
        ]
        indexes = [
            models.Index('workspace', Lower('email'), name='outsideperson_ws_email_idx'),
        ]

    def __str__(self) -> str:
        return f'{self.name or self.ref} ({self.via})'


@receiver(post_save, sender=EmailVerification, dispatch_uid='outside_people_email_verified')
def _email_verified(sender, instance, **kwargs):
    if instance.verified_at is not None:
        from ...outside_people import on_member_ready

        on_member_ready(instance.user)


@receiver(post_save, sender=WorkspaceMembership, dispatch_uid='outside_people_member_active')
def _member_active(sender, instance, **kwargs):
    if instance.status == WorkspaceMembership.Status.ACTIVE:
        from ...outside_people import on_member_ready

        on_member_ready(instance.user, instance.workspace_id)
