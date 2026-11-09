from django.db import models

from core.models import TimestampedModel


class RetiredBranch(TimestampedModel):
    """A branch name varic minted whose stream no longer exists — still refused.

    WHY A TOMBSTONE AND NOT A LOOKUP. `_varic_minted_here` asks the RunSession table
    whether varic ever minted a name, and `discard_stream` permanently DELETES the row.
    The git ref does not go with it: the branch is still on the remote, frequently with an
    open pull request, because discarding a stream is not consent to delete refs from
    somebody's repository. So the moment a stream is discarded, the lookup starts answering
    "no" for a name varic made and a new stream may nominate it — at which point
    `delivery.py` and `mergecell.py`, which dedupe pull requests by BARE BRANCH NAME, hand
    the new stream the discarded one's PR and its work lands on someone else's review
    thread with no error anywhere.

    `_varic_minted_here`'s own docstring already states the rule this closes — "the
    collision refusal must survive the hand-over". It survived ADOPTION (via
    `branch_adopted_at`) and not deletion.

    Only varic-minted names are recorded. A branch the USER nominated is theirs, and
    reserving it forever because they once pointed a stream at it would be varic taking
    over a namespace it was lent.
    """

    project = models.ForeignKey(
        'Project', on_delete=models.CASCADE, related_name='retired_branches'
    )
    name = models.CharField(max_length=200)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'name'], name='devtools_retiredbranch_unique_per_project'
            )
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f'RetiredBranch {self.name} (project {self.project_id})'
