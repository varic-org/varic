from django.db import models

from core.models import TimestampedModel


class ProjectRulebook(TimestampedModel):
    """A project's rules scan status. The rules themselves are a file (`devtools/rules_file.py`);
    `scan_state` follows the project's scan unit (`devtools/rulebook_scan.py`)."""

    class ScanState(models.TextChoices):
        PENDING = 'pending', 'Pending'
        SCANNING = 'scanning', 'Scanning'
        READY = 'ready', 'Ready'
        FAILED = 'failed', 'Failed'

    project = models.OneToOneField('Project', on_delete=models.CASCADE, related_name='rulebook')
    scan_state = models.CharField(
        max_length=20, choices=ScanState.choices, default=ScanState.PENDING
    )
    last_scanned_at = models.DateTimeField(null=True, blank=True)
    last_scan_commit = models.CharField(max_length=64, null=True, blank=True)
    scan_error = models.TextField(null=True, blank=True)

    def __str__(self):
        return f'Rulebook(project={self.project_id}, {self.scan_state})'
