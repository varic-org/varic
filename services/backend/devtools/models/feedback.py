from django.db import models

from core.models import TimestampedModel


class Feedback(TimestampedModel):
    """In-app user feedback (issue / idea / improvement) from the global feedback widget.
    Collected centrally; pulled to a local gitignored FEEDBACK.md via the /sync-feedback tool,
    which also pushes locally-resolved status back here."""

    class Type(models.TextChoices):
        ISSUE = 'issue', 'Issue'
        IDEA = 'idea', 'Idea'
        IMPROVEMENT = 'improvement', 'Improvement'

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_PROGRESS = 'in_progress', 'In progress'
        FIXED = 'fixed', 'Fixed'
        WONTFIX = 'wontfix', "Won't fix"

    type = models.CharField(max_length=20, choices=Type.choices, default=Type.ISSUE)
    body = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    source = models.CharField(max_length=20, blank=True, default='')  # web | desktop
    app_version = models.CharField(max_length=40, blank=True, default='')
    page = models.CharField(max_length=200, blank=True, default='')  # route / context
    submitted_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='feedback'
    )
    resolution_note = models.TextField(blank=True, default='')
    logs = models.TextField(
        null=True, blank=True
    )  # base64(gzip) app-log bundle (desktop "Send logs")

    # Desktop profile only (`devtools/feedback_forward.py`): whether this row has reached
    # the hosted server. Blank on hosted, and for a row that was never to be sent.
    forward_state = models.CharField(max_length=10, blank=True, default='', db_default='')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Feedback({self.type}: {self.body[:40]})'
