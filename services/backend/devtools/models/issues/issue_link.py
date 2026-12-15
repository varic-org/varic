from django.db import models

from core.models import TimestampedModel


class IssueLink(TimestampedModel):
    """A tracker issue a workstream is linked to. Optional: a workstream with none shows no
    issue anywhere. ONE `implements` link per workstream (owner, 2026-12-15) — its key is
    what `{ticket}` renders in the branch and pull request title, and what the pull request
    body says it implements. Varic never searches a tracker: the key is typed by a person
    (`origin=manual`) or an issue Varic created itself (`created_by_varic`)."""

    class Role(models.TextChoices):
        IMPLEMENTS = 'implements', 'Implements'
        RELATES = 'relates', 'Relates to'
        PARENT = 'parent', 'Part of'

    class Origin(models.TextChoices):
        MANUAL = 'manual', 'Typed by a person'

    session = models.ForeignKey('RunSession', on_delete=models.CASCADE, related_name='issue_links')
    key = models.CharField(max_length=64)
    # The address the connected tracker gave for this key; '' = no tracker, the key is
    # plain text.
    url = models.URLField(max_length=500, blank=True, default='')
    title = models.CharField(max_length=300, blank=True, default='')
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.IMPLEMENTS)
    origin = models.CharField(max_length=12, choices=Origin.choices, default=Origin.MANUAL)
    created_by_varic = models.BooleanField(default=False)
    # The tracker (`integrations.tracker`) the key was checked or created in when it was
    # linked; '' = none was connected, so nothing reads or writes the issue.
    tracker = models.CharField(max_length=40, blank=True, default='')
    # The pull request URL last commented on the issue ('' = none yet): the write-back says
    # each pull request once, however often its completion is replayed (`trackers.write_back`).
    writeback = models.CharField(max_length=500, blank=True, default='')
    linked_by = models.ForeignKey(
        'auth.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )

    class Meta:
        ordering = ['role', 'created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['session'],
                condition=models.Q(role='implements'),
                name='one_implementing_issue_per_workstream',
            ),
        ]

    def __str__(self):
        return f'{self.key} ({self.role})'
