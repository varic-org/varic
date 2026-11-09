from django.db import models

from core.models import TimestampedModel


class ExtensionQuestion(TimestampedModel):
    """One picture-based multiple choice put back to the designer (plan §8.4).

    THE HARD RULE IS A COLUMN CONSTRAINT HERE, not a convention. "The designer has
    left" — closed the tab, gone to lunch, on another machine — so a question that
    needs the live page to answer is a question that never gets answered. Every option
    therefore carries a `preview` built from an asset the PACKET already contains, and
    there is no free-text slot on this model at all. If the answer cannot be given from
    a notification hours later on a phone, it is not a question this table can hold.

    NO EXPIRY COLUMN, DELIBERATELY. Memo §2.5: human gates may wait forever by design;
    it is the `launch_run` park that the 2-hour TTL reaper kills. This row IS the gate
    park — the coding work for the confident marks is already queued and running while
    this sits open — so there is no lease, no reaper and no deadline. What happens if it
    is never answered is stated up-front in `on_no_answer` and lands in the PR body, so
    "never answered" has a defined behaviour rather than being a silent drop.

    An answered question is also a LABELED TRAINING EXAMPLE (plan §8.4: the clarification
    loop and the learning loop are the same loop). The chosen option is written back onto
    the ExtensionVerdict as `human_agreed`, which is why that column is tri-state.
    """

    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        ANSWERED = 'answered', 'Answered'
        # The install cannot receive questions (no `answer_questions` capability) or the
        # packet carries no artifact to draw an option from. NOT a park: the change is
        # skipped and its candidates are reported in the PR body instead.
        UNDELIVERABLE = 'undeliverable', 'Undeliverable — degraded to skip-and-report'

    class OnNoAnswer(models.TextChoices):
        SKIP_AND_REPORT = 'skip_and_report', 'Skip the change and say so in the PR'

    build = models.ForeignKey('ExtensionBuild', on_delete=models.CASCADE, related_name='questions')
    # Ids INTO the packet, exactly like ExtensionVerdict's — the packet interior is never
    # normalized into tables, so these are references into a document.
    entry_id = models.CharField(max_length=64, blank=True, default='')
    route_id = models.CharField(max_length=64, blank=True, default='')
    # Unique per build, and the answer maps BY this id — the same reason
    # plans_core.parse_questions_fence REFUSES duplicate ids rather than deduplicating.
    question_id = models.CharField(max_length=64)
    text = models.TextField()
    # [{id, label, recommended, evidence, preview:{asset_id, kind, target_id, rect}}] —
    # plans_core's normalized shape plus `preview`, which is what makes it picture-choice.
    options = models.JSONField(default=list)
    on_no_answer = models.CharField(
        max_length=32, choices=OnNoAnswer.choices, default=OnNoAnswer.SKIP_AND_REPORT
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    undeliverable_reason = models.CharField(max_length=200, blank=True, default='')
    answered_option_id = models.CharField(max_length=64, blank=True, default='')
    answered_at = models.DateTimeField(null=True, blank=True)
    answered_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    # The ticket the answer minted, on the SAME stream and therefore the same branch and
    # the same PR (plan §8.3: answers amend the PR, one commit per change).
    amend_ticket_id = models.CharField(max_length=20, blank=True, default='')

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['build', 'question_id'], name='one_extension_question_per_id'
            )
        ]

    def __str__(self):
        return f'{self.build_id}:{self.question_id} [{self.status}]'
