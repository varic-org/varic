"""Who may use a restricted Connection (`Connection.access`): chosen members, and chosen agents
for everyone who talks to them.

A LEAF beside `models_config`: it names its models by label and imports no sibling.
`models.py` re-exports it. The one reader is `devtools.connection_scope.usable`.
"""

from django.db import models

from core.models import TimestampedModel


class ConnectionGrant(TimestampedModel):
    """One member's, or one agent's, use of one restricted connection. A member's points at the
    MEMBERSHIP, so a person who leaves or is removed from the workspace loses it with that row;
    an agent's goes with the agent."""

    connection = models.ForeignKey(
        'agentbuilder.Connection', on_delete=models.CASCADE, related_name='grants'
    )
    membership = models.ForeignKey(
        'devtools.WorkspaceMembership',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='connection_grants',
    )
    agent = models.ForeignKey(
        'devtools.Agent',
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='connection_grants',
    )
    granted_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['connection', 'membership'], name='one_grant_per_connection_member'
            ),
            models.UniqueConstraint(
                fields=['connection', 'agent'],
                condition=models.Q(agent__isnull=False),
                name='one_grant_per_connection_agent',
            ),
            models.CheckConstraint(
                condition=models.Q(membership__isnull=False, agent__isnull=True)
                | models.Q(membership__isnull=True, agent__isnull=False),
                name='grant_to_member_or_agent',
            ),
        ]

    def __str__(self):
        return f'ConnectionGrant {self.pk} connection={self.connection_id}'
