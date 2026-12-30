"""Who may use a restricted Connection (`Connection.access`): chosen members.

A LEAF beside `models_config`: it names its models by label and imports no sibling.
`models.py` re-exports it. The one reader is `devtools.connection_scope.usable`.
"""

from django.db import models

from core.models import TimestampedModel


class ConnectionGrant(TimestampedModel):
    """One member's use of one restricted connection. It points at the MEMBERSHIP, so a person
    who leaves or is removed from the workspace loses it with that row."""

    connection = models.ForeignKey(
        'agentbuilder.Connection', on_delete=models.CASCADE, related_name='grants'
    )
    membership = models.ForeignKey(
        'devtools.WorkspaceMembership', on_delete=models.CASCADE, related_name='connection_grants'
    )
    granted_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['connection', 'membership'], name='one_grant_per_connection_member'
            ),
        ]

    def __str__(self):
        return f'ConnectionGrant {self.pk} connection={self.connection_id}'
