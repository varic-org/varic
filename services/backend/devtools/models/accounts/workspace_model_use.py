from django.conf import settings
from django.db import models

from core.models import TimestampedModel

from ... import this_computer


class WorkspaceModelUse(TimestampedModel):
    """A model the workspace ran work on, of a provider whose models are typed and looked up
    live (`providers.py` `live_models`): the picker's "Used before". Written after a run that
    succeeded, never on a pick (`model_use.record_use`), so a typo never enters.

    `model` is the provider's own id (`anthropic/claude-sonnet-4.5`), its namespace prefix
    off. On this computer the rows are the hosted workspace's that was active when the work
    ran (`this_computer`), like its just-me keys."""

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='+')
    cloud_workspace_id = models.PositiveBigIntegerField(
        null=True, blank=True, db_index=True, default=this_computer.tag
    )
    provider = models.CharField(max_length=60)
    model = models.CharField(max_length=200)
    last_used_at = models.DateTimeField()
    last_used_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    class Meta:
        ordering = ['-last_used_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'provider', 'model'],
                condition=models.Q(cloud_workspace_id__isnull=True),
                name='one_model_use_per_workspace',
            ),
            models.UniqueConstraint(
                fields=['workspace', 'cloud_workspace_id', 'provider', 'model'],
                condition=models.Q(cloud_workspace_id__isnull=False),
                name='one_model_use_per_cloud_workspace',
            ),
        ]

    def __str__(self):
        return f'{self.provider}/{self.model} in workspace {self.workspace_id}'
