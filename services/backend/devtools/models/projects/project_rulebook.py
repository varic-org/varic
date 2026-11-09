from django.db import models

from core.models import TimestampedModel


class ProjectRulebook(TimestampedModel):
    """Per-project codebase rulebook (one per Project). DB is the source of truth;
    CODEBASE_RULEBOOK.md is a rendered export, never the source.
    Operational columns (scan_*) ship in M1 but are populated by the M2 scanner."""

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
    export_cache = models.TextField(null=True, blank=True)
    export_rendered_at = models.DateTimeField(null=True, blank=True)
    export_hash = models.CharField(max_length=64, null=True, blank=True)

    # Operational (added in M1, populated by the M2 scanner lifecycle).
    scan_lease_expires_at = models.DateTimeField(null=True, blank=True)
    scan_heartbeat_at = models.DateTimeField(null=True, blank=True)
    scan_attempts = models.PositiveIntegerField(default=0)
    scan_started_at = models.DateTimeField(null=True, blank=True)
    scan_id = models.CharField(max_length=64, null=True, blank=True)

    system_md = models.TextField(blank=True, default='')
    user_md = models.TextField(blank=True, default='')

    # Responsive idiom-conformance profile. Structured detection of the repo's
    # responsive idiom, derived at scan-result from the auditor's detected stack/mechanism/
    # breakpoints/confidence via the code-owned static map (devtools/responsive_profile.py).
    # null = not detected (no responsive info in the scan). Shape:
    # {styling_stack, responsive_mechanism, responsive_method, breakpoints, confidence,
    #  evidence, in_scope}. Rendered into the injected rulebook as a conformance/decline rule.
    responsive_profile = models.JSONField(null=True, blank=True)

    def __str__(self):
        return f'Rulebook(project={self.project_id}, {self.scan_state})'
