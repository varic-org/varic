from django.db import models

from core.models import TimestampedModel


class ProjectLesson(TimestampedModel):
    """Per-project learned lesson (ReasoningBank). Many rows per project; retrieved
    selectively (the learned twin of ProjectRulebook, which injects one blob wholesale).
    Prompt-only — a lesson is NEVER written to a customer worktree file."""

    class Kind(models.TextChoices):
        AVOID = 'avoid', 'Avoid'
        PREFER = 'prefer', 'Prefer'
        FACT = 'fact', 'Fact'

    class Outcome(models.TextChoices):
        SUCCESS = 'success', 'Success'
        FAILURE = 'failure', 'Failure'
        MIXED = 'mixed', 'Mixed'

    class LessonStatus(models.TextChoices):
        ACTIVE = 'active', 'Active'
        RETIRED = 'retired', 'Retired'
        SUPERSEDED = 'superseded', 'Superseded'

    project = models.ForeignKey('Project', on_delete=models.CASCADE, related_name='lessons')
    agent = models.CharField(
        max_length=100, blank=True, default=''
    )  # persona/domain slug that learned it → recall scope
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.AVOID)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True, default='')  # situation → what was tried → outcome → why
    tags = models.JSONField(default=list)  # retrieval keys
    path_globs = models.JSONField(default=list)  # files/areas it applies to
    outcome = models.CharField(max_length=10, choices=Outcome.choices, default=Outcome.FAILURE)
    source_run = models.ForeignKey(
        'Run', null=True, blank=True, on_delete=models.SET_NULL, related_name='lessons_produced'
    )
    source_job = models.ForeignKey(
        'RunJob', null=True, blank=True, on_delete=models.SET_NULL, related_name='lessons_produced'
    )
    confidence = models.FloatField(default=0.5)
    hit_count = models.PositiveIntegerField(default=0)  # times surfaced (recall)
    helped_count = models.PositiveIntegerField(
        default=0
    )  # times recalled into a clean run (grounded positive signal)
    last_used_at = models.DateTimeField(null=True, blank=True)
    miss_count = models.PositiveIntegerField(
        default=0
    )  # recalled-but-recurred count (decay signal)
    last_recurred_at = models.DateTimeField(
        null=True, blank=True
    )  # last time it failed to prevent its own mistake
    status = models.CharField(
        max_length=10, choices=LessonStatus.choices, default=LessonStatus.ACTIVE
    )
    superseded_by = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL, related_name='supersedes'
    )
    content_hash = models.CharField(max_length=64, db_index=True, default='')  # dedup key

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['project', 'status', 'agent'], name='devtools_pr_proj_stat_idx')
        ]

    def __str__(self):
        return f'Lesson(project={self.project_id}, {self.kind}: {self.title[:40]})'
