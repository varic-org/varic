from django.db import models

from core.models import TimestampedModel


class ProjectSettingChange(TimestampedModel):
    """Audit trail of owner-driven changes to a Project setting (one row per change).
    Currently used by the ReasoningBank-mode endpoint; generic by design (field +
    old/new value) so other settings can log here too."""

    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='setting_changes')
    field = models.CharField(max_length=64)
    old_value = models.CharField(max_length=200, blank=True, default='')
    new_value = models.CharField(max_length=200, blank=True, default='')
    changed_by = models.ForeignKey(
        'auth.User',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='project_setting_changes',
    )

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.field}: {self.old_value!r}→{self.new_value!r} (project={self.project_id})'
