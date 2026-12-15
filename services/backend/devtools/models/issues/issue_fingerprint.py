from django.db import models

from core.models import TimestampedModel


class IssueFingerprint(TimestampedModel):
    """The issue Varic created for one recurring finding, per workspace. A finding with a
    fingerprint seen before is new evidence: it is commented on this issue — never a second
    issue, never a reopen, never a status change, never a search (`tracker_agents.file`).
    Per tracker: a workspace that moves to another tracker files the finding there afresh.
    A row with no `key` is a claim: that finding's issue is being created right now."""

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='+')
    fingerprint = models.CharField(max_length=200)
    tracker = models.CharField(max_length=40)
    key = models.CharField(max_length=64, blank=True, default='')
    url = models.URLField(max_length=500, blank=True, default='')
    seen = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'tracker', 'fingerprint'],
                name='one_issue_per_finding_fingerprint',
            ),
        ]

    def __str__(self):
        return f'{self.fingerprint} -> {self.key}'


class PullRequestComment(TimestampedModel):
    """An agent's pull request said on an issue (`trackers.write_back_pr`), so a replay never
    says it twice. Claimed before the tracker is called; dropped if the tracker refused."""

    workspace = models.ForeignKey('Workspace', on_delete=models.CASCADE, related_name='+')
    tracker = models.CharField(max_length=40)
    key = models.CharField(max_length=64)
    pr_url = models.URLField(max_length=500)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'key', 'pr_url'], name='one_comment_per_pull_request'
            ),
        ]

    def __str__(self):
        return f'{self.key} <- {self.pr_url}'
