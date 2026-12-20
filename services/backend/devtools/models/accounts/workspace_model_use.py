from django.conf import settings
from django.db import models

from core.models import TimestampedModel


class WorkspaceModelUse(TimestampedModel):
    """A model the workspace ran work on, of a provider whose models are typed and looked up
    live (`providers.py` `live_models`): the picker's "Used before". Written after a run that
    succeeded, never on a pick (`model_use.record_use`), so a typo never enters.

    `model` is the provider's own id (`anthropic/claude-sonnet-4.5`), its namespace prefix
    off."""

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='+')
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
                fields=['workspace', 'provider', 'model'], name='one_model_use_per_workspace'
            ),
        ]

    def __str__(self):
        return f'{self.provider}/{self.model} in workspace {self.workspace_id}'
